#!/usr/bin/env -S python3 -EBS
"""Twiggle: reusable Git workspaces for parallel coding agents."""

import fcntl
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import time
from contextlib import ExitStack
from functools import partial
from pathlib import Path

import _bytecode
import agents
import alignment
import components
import leftovers
import processes
import provisioning
import selection
import services
from discovery import (
    HALF_MADE,
    RETRY_AFTER,
    STOPS,
    Refused,
    changes,
    default_branch,
    describe,
    git,
    git_retried,
    kind_of,
    moved_submodules,
    preserved,
    profile,
    say,
    uninterrupted,
    validate_checkout,
    verify_switch,
)
from orchestration import budget, classify
from outcome import complain
from policy import live_limit, pool_limit, predicted, pressure, retirement
from registry import (
    BranchChanged,
    Registry,
    Sealed,
    lease_matches,
    reserve,
    seal,
    write_json,
)
from releasing import (
    agent_release,
    automatic_release,
    collect,
    idle,
    in_transition,
    recover_interrupted,
    release,
    remove,
    resolve,
    undo,
)
from runtime import (
    admit,
    discover_live,
    launch_key,
    prepare_live,
    queue,
    reuse_live,
    stop_live,
)


def default_base(reg):
    root = reg.root
    if "origin" in git(root, "remote").splitlines():
        # Concurrent requests can share a completed fetch, never a failed or stale one.
        reg.home.mkdir(exist_ok=True, mode=0o700)
        stamp = reg.home / "fetch.json"
        previous = stamp.read_bytes() if stamp.exists() else None
        with (reg.home / "fetch.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not stamp.exists() or stamp.read_bytes() == previous:
                git_retried(root, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
                            "origin", "+HEAD:refs/twiggle/base")
                write_json(stamp, {"generation": secrets.token_hex(8)})
            return resolve(root, "refs/twiggle/base")
    for name in ("main", "master"):
        if git_retried(root, "branch", "--list", name):
            return resolve(root, "refs/heads/" + name)
    raise Refused("no origin or local main/master; specify a committed --base REF")


def describe_base(reg, root, summary, *, publish=False):
    cache = reg.home / "profile.json"
    try:
        saved = json.loads(cache.read_text())
    except (OSError, ValueError):
        saved = {}
    if (not isinstance(saved, dict) or saved.get("fingerprint") != summary["fingerprint"]
            or saved.get("component_fingerprints") != summary["component_fingerprints"] or not reg.cacheable):
        saved = describe(root, summary)
        if publish and reg.cacheable:
            write_json(cache, saved)
    return saved


def environment(reg, root, clean_base=None, *, head=None):
    summary = clean_base or (reg.committed(head) if head else profile(root, "HEAD"))
    saved = describe_base(reg, root, summary, publish=bool(clean_base))
    modified = [] if clean_base else [path for path in changes(root) if kind_of(path)]
    return {**saved, "modified_inputs": modified}


def reusable(reg, key, slot, cold):
    path = idle(reg, key, slot)
    modules = path / "node_modules"
    if slot.get("npm_key") and (not cold or os.path.lexists(modules)):
        # Even a cold task can run what it finds, so check before handing over
        # dependencies Twiggle installed: an earlier lease must not leave changes.
        from snapshots import directory_stamps

        if (modules.is_symlink() or not modules.is_dir()
                or modules.stat().st_ino != slot.get("npm_inode")):
            raise Refused("dependency directory replaced")
        full, reuse = directory_stamps(modules)
        # Slots recorded before the reuse stamp existed are held to the strict one.
        expected, actual = ((slot["npm_reuse_stamp"], reuse) if slot.get("npm_reuse_stamp")
                            else (slot.get("npm_stamp"), full))
        if actual != expected:
            raise Refused("managed dependencies changed since Twiggle installed them")
    for part, mark in slot.get("components", {}).items():
        kind, _, scope = part.partition(":")
        venv = path / scope / ".venv"
        if kind == "node" and mark.get("sync_tree") and os.path.lexists(modules) and not slot.get("npm_key"):
            from snapshots import directory_stamps

            if directory_stamps(modules)[1] != mark["sync_tree"]:
                raise Refused("managed dependencies changed since sync")
        # Like node_modules above: a Python environment set up through Twiggle
        # must be as setup left it. Once someone deletes it there is nothing to check.
        if kind == "python" and mark.get("tree") and os.path.lexists(venv):
            import python_env

            if python_env.tree_stamp(venv, mark["tree"]) != mark["tree"]:
                raise Refused("managed Python environment changed since Twiggle set it up")
    changed = components.altered(slot)
    if changed:
        raise components.Altered(changed)
    return path


def inventory(reg, cleanup=False):
    def inspect_slot(key):
        slot = reg.slots[key]
        row = {name: slot.get(name) for name in ("path", "branch", "owner", "updated")}
        row.update(id=key, kind="borrowed" if slot.get("borrowed") else "pool")
        row["recorded_components"] = sorted(slot.get("components", {}))
        try:
            if slot.get("lease"):
                reg.find_lease(Sealed(slot["lease"]))
                row["requested_components"] = slot.get("needs", [])
                if slot.get("agent"):
                    row["agent"] = agents.public_state(reg, key, slot)
                row["state"] = "running" if reg.busy(key) else "reserved"
                if row["state"] == "running":
                    live = discover_live(reg, key, slot)
                    if live:
                        row["live"] = live
                if time.time() - slot["updated"] > 86400:
                    row["review"] = "reservation older than 24h; confirm owner before release"
            else:
                idle(reg, key, slot, removing=cleanup)
                row["state"] = "removable" if cleanup else "available"
                row["prepared_for"] = slot.get("prepared")
        except BranchChanged as error:
            row.update(state="review", reason=str(error), checked_out_branch=error.branch)
        except (Refused, OSError) as error:
            if reg.reclaimable(key, slot):
                row.update(state="reclaimable", reason="Missing directory; Twiggle can free this slot when needed")
            else:
                row.update(state="review", reason=str(error))
                if reg.recoverable(key, slot):
                    row["recover"] = slot.get("branch") or key
        return row

    # All readers see the same locked journal and worktree listing.
    trees = reg.trees
    if len(reg.slots) > 1:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=4) as pool:
            slots = list(pool.map(inspect_slot, reg.slots))
    else:
        slots = [inspect_slot(key) for key in reg.slots]
    known = {row["path"] for row in slots}
    for path, info in trees.items():
        if path not in known:
            slots.append({"path": path, "branch": info.get("branch"), "state": "protected",
                          "kind": "primary" if path == str(reg.primary) else "external"})
    return slots


def inspect(reg):
    from concurrent.futures import ThreadPoolExecutor

    def manifests():
        return describe_base(reg, reg.root, reg.committed(reg.resolved))

    with ThreadPoolExecutor(max_workers=2) as pool:
        metadata = pool.submit(manifests)
        edits = pool.submit(changes, reg.root)
        rows = inventory(reg)
    env = {**metadata.result(), "modified_inputs": [p for p in edits.result() if kind_of(p)]}
    return {"worktrees": rows, "profile": env, "predicted_npm_slots": predicted(reg.history, env["fingerprint"]),
            "deps_totals": reg.totals, "low_disk": pressure(reg.root)}


def choose(reg, summary, skipped, *, env, handoff=False, cold=False, fresh=False, needs=(), npm=False, explain=False):
    if handoff:
        path = str(reg.root)
        if any(slot["path"] == path for slot in reg.slots.values()):
            raise Refused("checkout already registered; use its lease", code="primary_leased", then=("twiggle", "status"))
        key = secrets.token_hex(8)
        return key, {"path": path, "borrowed": True}, "handoff", {
            "id": key, "action": "handoff", "reason": "explicit handoff", "candidates": {}}

    choice = selection.pick(reg, summary, skipped, env=env, cold=cold, fresh=fresh, needs=needs,
                            npm=npm, explain=explain)
    if choice["action"] == "reuse":
        key = choice["id"]
        return key, reg.slots[key], "reused", choice
    if choice["action"] == "blocked":
        stuck = sum(reg.recoverable(key, slot) for key, slot in reg.slots.items())
        # Idle, but set up from other npm inputs: neither reused nor removed on its own yet.
        stale = [key for key, slot in reg.slots.items() if slot.get("npm_key")
                 and not selection.exclusion(key, slot, skipped, fresh)]
        raise Refused("pool full; inspect reservations and review blocked slots" + (
            f"; {len(stale)} idle with packages from an earlier package-lock.json. Free one with twiggle gc --remove "
            f"{stale[0]}, or use --cold for a task that needs no packages" if stale else "") + (
            f"; {stuck} can be freed with twiggle recover in a separate terminal (see twiggle status)" if stuck else ""),
            code="pool_full", then=("twiggle", "status"))
    key = secrets.token_hex(8)
    path = reg.pool_folder(create=True) / key
    if key in reg.slots or os.path.lexists(path):
        raise Refused(f"pool path {str(path)!a} is occupied")
    return key, {"path": str(path)}, "created", dict(choice, id=key)


def create_worktree(reg, key, slot, base, branch=None):
    flags = ["--no-track", "-b", branch] if branch else ["--detach"]
    path = Path(slot["path"])
    # Git can meet a peer's half-made entry *after* creating our branch, so
    # git_retried isn't safe here. Serialize only registration, not file
    # population or checkout hooks.
    with (reg.home / "register.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for delay in (*RETRY_AFTER, None):
            try:
                git(reg.root, "worktree", "add", "--quiet", "--no-checkout", *flags, str(path), base)
                break
            except Refused as error:
                # A non-Twiggle peer may be registering a checkout too. Never
                # replay a transition that left a path or a branch behind.
                if (delay is None or not HALF_MADE.search(str(error)) or os.path.lexists(path)
                        or (branch and git_retried(reg.root, "branch", "--list", branch))):
                    raise
                time.sleep(delay)
    git(path, "checkout", "--quiet", "--no-overwrite-ignore")
    gitdir = Path(git(path, "rev-parse", "--absolute-git-dir"))
    (gitdir / f"{reg.home.name}-id").write_text(key)
    slot["gitdir"] = str(gitdir)


def not_undone(reg, key, slot):
    return (f"Twiggle could not safely undo this, so nothing else can use {slot['path']!a}. "
            f"Check what is in it, then {reg.recovery_hint(key, slot)}.")


def explain(error, outcome, stuck=None):
    """Say what is left after a failed or interrupted command. `stuck` is the
    command that frees a workspace nobody can use now."""
    if isinstance(error, KeyboardInterrupt):
        raise KeyboardInterrupt(outcome) from error
    message = f"{error}\n{outcome}"
    raise (Refused(message, code="needs_recovery", ask_user=stuck) if stuck else Refused(message, like=error)) from error


def acquire(reg, args):
    branch = args.branch
    if git(reg.root, "check-ref-format", "--branch", branch) != branch:
        raise Refused("use a literal new branch name", code="invalid_branch")
    # switch -c and worktree add -b atomically reject existing branches. Check
    # first as well, so undoing a failed acquire can't meet an older branch.
    ref = "refs/heads/" + branch
    exists = ref in git(reg.root, "for-each-ref", "--format=%(refname)", ref).split("\n")
    if not exists and args.base is None:
        # A teammate's branch, or this one pushed and then deleted here. A new
        # branch with that name from the default one would lack its commits.
        theirs = git(reg.root, "for-each-ref", "--count=1", "--format=%(refname:lstrip=2)", f"refs/remotes/*/{branch}")
        if theirs:
            raise Refused(f"a branch named {branch!a} already exists as {theirs}; to build on its commits, add "
                          f"--base {shlex.quote(theirs)}. For other work, choose another name", code="branch_exists")
    base = reg.resolved or default_base(reg)
    summary = reg.committed(base, for_publication=True)
    fingerprint = summary["fingerprint"]
    needs = args.needs or []
    hint = args.task or getattr(args, "prompt", None)
    plan = None
    if hint and not (needs or args.cold or getattr(args, "npm", False)):
        plan = classify(hint, summary)
        needs, args.cold = plan["needs"], plan["cold"]
    if not set(needs).issubset(summary["component_fingerprints"]):
        raise Refused("requested component has no recognized setup inputs at the selected base")
    skipped = {}
    token = secrets.token_hex(16)
    if args.action == "work":
        from integration import preset_lease

        token = preset_lease() or token
    while True:
        with reg.locked():
            if args.action == "work":
                from integration import binding, bound_slots

                if any(s["path"] == str(reg.root) for s in reg.slots.values()):
                    raise Refused("primary checkout already leased; check the existing reservation",
                                  code="primary_leased", then=("twiggle", "status"))
                if not args.parallel and bound_slots(reg, args.chat_identity):
                    raise Refused("this chat already has a reservation; run twiggle current --all. "
                                  "Only for a new independent task, use work HOST BRANCH --parallel",
                                  code="chat_has_reservation", then=("twiggle", "current", "--all"))
            taken = next(((k, s) for k, s in reg.slots.items() if s.get("lease") and s["branch"] == branch), None)
            if taken:
                stuck = reg.recoverable(*taken)
                raise Refused("task branch is already reserved" + (f"; {reg.recovery_hint(*taken)}" if stuck else ""),
                              code="branch_reserved", then=("twiggle", "status"),
                              ask_user=reg.recovery(*taken) if stuck else None)
            if exists:
                raise Refused(f"a branch named {branch!a} already exists; choose another name, and add "
                              "--base with this branch to build on its commits", code="branch_exists")
            if any(s.get("lease") and lease_matches(s["lease"], token) for s in reg.slots.values()):
                raise Refused("preset lease is already in use")
            unset, child_env = alignment.snapshot(reg)
            key, candidate, action, choice = choose(
                reg, summary, skipped, env=child_env, handoff=args.handoff, cold=args.cold, fresh=args.fresh,
                needs=needs, npm=getattr(args, "npm", False), explain=args.explain)
            previous = reg.slots.get(key)
            slot = dict(candidate, branch=branch, owner=args.owner, lease=seal(token), source=args.action,
                          updated=int(time.time()), base=base, setup=fingerprint, cold=args.cold, needs=needs)
            slot.pop("chat", None)
            if args.action == "work" and args.chat_identity:
                slot["chat"] = binding(slot["lease"], args.chat_identity)
            if args.action == "start":
                slot["agent"] = args.agent
            pending = reg.begin(key, slot, "acquire", reclaim=choice.get("reclaim", ()))
        path = Path(slot["path"])
        try:
            before = None
            if action == "reused":
                with processes.guard_switch(reg, path):
                    reusable(reg, key, previous, args.cold)
                    if moved_submodules(path, base):
                        raise Refused("submodules are at another commit")
                before = reg.trees[str(path)]
            elif action == "handoff":
                with processes.guard_switch(reg, path):
                    before = reg.trees.get(str(path))
                    validate_checkout(path, before, pooled=False)
                slot.update(original_branch=before.get("branch"), original_head=before["HEAD"])
                # Persist restoration details before touching a borrowed checkout.
                updated = dict(slot, pending="acquire", previous=None)
                reg.finish(key, pending, updated)
                pending = updated
            break
        except components.Altered as error:
            # A task that adds a package is ordinary, so this doesn't block the
            # slot. Forget the setup and choose again: another may still match.
            reg.finish(key, pending, components.without(previous, error.parts))
        except (Refused, OSError) as error:
            reg.finish(key, pending, previous)
            if action != "reused":
                raise
            # Never copy a Git diagnostic, path, process ID or port into a receipt.
            skipped[key] = ("active listener" if str(error).startswith("TCP listener in this checkout")
                            else "checkout needs review")
        except KeyboardInterrupt:
            with uninterrupted():
                reg.finish(key, pending, previous)  # Nothing but checks has run.
            raise

    put_back = None if action == "handoff" else lambda: undo(reg, key, pending, previous)
    try:
        with reg.switching(key, pending, previous, before, put_back):
            if action == "created":
                create_worktree(reg, key, slot, base, branch)
            else:
                git(path, "switch", "--quiet", "--no-overwrite-ignore", "--no-track", "-c", branch, base)
                if action == "handoff":
                    slot["gitdir"] = git(path, "rev-parse", "--absolute-git-dir")
            verify_switch(path, base, branch)
            reg.refresh_trees()
            reg.confirm_branch(key, slot)
            reg.publish_inputs()
            env = environment(reg, path, clean_base=summary)
            if slot.get("prepared") != fingerprint:
                slot.pop("prepared", None)
            report = components.report(slot, env, child_env)
            if args.explain:
                report["selection"] = choice
            counts = {action: 1, "requested": len(needs),
                      "matched": len(set(needs).intersection(report["matching_components"]))}
            if args.action in MOVES:
                # Too late to stop: once this is saved, the caller must get its lease.
                for name in STOPS:
                    signal.signal(name, signal.SIG_IGN)
            reg.finish(key, pending, slot, counts=counts)
    except (Refused, OSError, ValueError, KeyError, KeyboardInterrupt) as error:
        if in_transition(reg, key, pending):
            explain(error, not_undone(reg, key, slot), reg.recovery(key, slot))
        with reg.locked(read_only=True):
            saved = reg.slots.get(key) == slot
        if not saved:
            explain(error, "Nothing was reserved.")
    files = {}
    if not slot.get("borrowed"):
        import sensitive

        copied, not_copied = sensitive.copy_in(reg, path)
        files = {**({"copied": copied} if copied else {}), **({"not_copied": not_copied} if not_copied else {})}
    return {"action": action, "id": key, "path": str(path), "lease": token,
            "branch": branch, "base": base, "profile": env, "plan": plan, "python_alignment": unset, **files, **report}


def check(reg, token):
    key, slot = reg.find_lease(token)
    unset, child_env = alignment.snapshot(reg)
    env = environment(reg, Path(slot["path"]), head=reg.trees[slot["path"]]["HEAD"])
    running = reg.busy(key)
    return {"id": key, "path": slot["path"], "branch": slot["branch"], "profile": env,
            "agent": agents.public_state(reg, key, slot),
            **components.report(slot, env, child_env), "python_alignment": unset, "running": running,
            "live": discover_live(reg, key, slot) if running else None}


def mcp_hold():
    from integration import session_value

    own = session_value("TWIGGLE_MCP_HOLD")
    return own if own and re.fullmatch(r"run-[0-9a-f]{16}", own) else None


def enforce_timeout():
    """`twiggle mcp` stops this command's process group when its time is up.
    If the server is gone by then, the group stops itself a little later, so
    a client that quit never leaves a command running without end.
    Returns the function that finishes a stop already under way."""
    from integration import session_value

    limit, overdue = session_value("TWIGGLE_MCP_TIMEOUT") or "", False
    if not (mcp_hold() and limit.isdecimal() and os.getpgrp() == os.getpid()):
        return lambda: None

    def stop(number, frame):
        nonlocal overdue
        if overdue:
            os.killpg(0, signal.SIGKILL)  # Ends this process too.
        overdue = True
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.alarm(STOP_GRACE)
        os.killpg(0, signal.SIGTERM)

    def finish():
        while overdue:
            signal.pause()  # Others in the group may be ignoring SIGTERM.

    signal.signal(signal.SIGALRM, stop)
    signal.alarm(int(limit) + 2 * STOP_GRACE)
    return finish


STOP_GRACE = 10  # Seconds between SIGTERM and SIGKILL, as in mcp_server.


def published(reg, stem):
    """True once some slot's hold folder records this process group for `stem`.
    Read through checked folder descriptors: a planted link is never followed."""
    from registry import SLOT_ID, HoldFile, hold_folder

    try:
        with hold_folder(reg.home) as holds:
            for key in os.listdir(holds):
                if not SLOT_ID.fullmatch(key):
                    continue
                try:
                    with hold_folder(reg.home, key) as folder:
                        if HoldFile(folder, f"{stem}.pgid").read_text() == str(os.getpgrp()):
                            return True
                except (FileNotFoundError, Refused, ValueError):
                    pass
    except FileNotFoundError:
        pass
    return False


def run_gate(reg, stem):
    """`twiggle mcp` publishes this command's process group before anything
    may run, so a failure to record it can never leave the command unsupervised.
    Waits without holding any lock; the stem is unique across slots."""
    deadline = time.monotonic() + 30
    while True:
        if published(reg, stem):
            return
        if time.monotonic() >= deadline:
            raise Refused("the MCP server did not record this command; it was not run")
        time.sleep(0.02)


def run(reg, args):
    if not args.command:
        raise Refused("supply a command after --")
    args.mapping = None
    if args.routes is not None:
        import routing

        if not args.route_check:
            raise Refused("--routes requires an explicit --route-check executable")
        args.mapping = routing.validate(reg, args, args.services or ())
        # A queue uses the existing Redis login. Never request a third engine.
        args.services = [kind for kind in args.services if kind != "queue"]
    elif args.route_check is not None or "queue" in (args.services or ()):
        raise Refused("--route-check and Redis queues require --routes")
    provisioning.configure(args)
    if args.services and not (args.live or args.reuse_live):
        raise Refused("--services requires --live or --reuse-live")
    if args.wait is not None and (not (args.live or args.reuse_live) or not 1 <= args.wait <= 86400):
        raise Refused("--wait requires a live command and 1 to 86400 seconds")
    if args.priority and not args.wait:
        raise Refused("--priority requires --wait")
    if args.orphan_grace is not None and (not (args.live or args.reuse_live) or not 1 <= args.orphan_grace <= 3600):
        raise Refused("--orphan-grace requires a live command and 1 to 3600 seconds")
    if args.release_on_success and (args.reuse_live or args.prepare or args.prepare_part or args.patch):
        raise Refused("--release-on-success requires a final check or --live command")
    preparing = args.prepare or args.prepare_part
    finish_stop = enforce_timeout()
    if mcp_hold():
        run_gate(reg, mcp_hold())
    with ExitStack() as stack:
        descriptors = []
        with reg.locked(read_only=not preparing):
            key, slot = reg.find_lease(args.lease)
            _, env = alignment.snapshot(reg)
            for name in ("TWIGGLE_POSTGRES_URL", "TWIGGLE_REDIS_URL"):
                env.pop(name, None)
            if args.release_on_success and (slot.get("borrowed") or reg.host_busy(key)
                                            or slot.get("agent", {}).get("state", "paused") != "paused"):
                raise Refused("automatic release requires a managed lease with no attached host")
            path = Path(slot["path"])
            env["PWD"] = str(path)
            if args.mapping:
                args.route_check = routing.verifier(args.route_check, path)
                args.route_identity = routing.identity(args.route_check)
            if args.live or args.reuse_live:
                if args.services and slot.get("borrowed"):
                    raise Refused("shared services require a managed pool workspace")
                if args.orphan_grace and slot.get("borrowed"):
                    raise Refused("automatic retirement requires a managed pool workspace")
                launch = launch_key(slot["lease"], args.command, env, args.services)  # Stored form: stable.
                if args.mapping:
                    launch = launch_key(launch, args.route_check, args.mapping)
            running = reserve(reg.command_lock(key))
            if not running:
                if args.reuse_live:
                    print(json.dumps(reuse_live(reg, key, slot, launch), indent=2))
                    return 0
                raise Refused("another command is running in this workspace", code="workspace_busy",
                              then=("twiggle", "status"))
            descriptors.append(stack.enter_context(running).fileno())
            states = reg.holds(key, own=mcp_hold())
            if "active" in states.values():
                raise Refused("a process from an earlier command is still running in this workspace; "
                              "wait for it to exit (twiggle status shows the workspace as running)",
                              code="workspace_busy", then=("twiggle", "status"))
            if states:
                raise Refused("an earlier command's output relay stopped unexpectedly; after making sure none "
                              "of its processes still run, recover the workspace with twiggle recover BRANCH",
                              code="needs_recovery", ask_user=reg.recovery(key, slot))
            if preparing or args.level:
                before = environment(reg, path)
            if args.level:
                hit = provisioning.guard(args, slot, before, env)
                if hit:
                    print(json.dumps(hit))
                    return 0
            if preparing:
                if components.modified(before, args.prepare_part) or not before["inputs"]:
                    raise Refused("preparation requires committed, recognized setup inputs")
                if args.prepare_part:
                    if args.prepare_part not in before["component_fingerprints"]:
                        raise Refused("no recognized setup inputs for this component")
                    components.dependency_path(path, args.prepare_part)
                reg.begin_setup(slot, args.prepare_part)
        # Keep only the workspace and optional live permit locked while the child runs.
        supervised = (args.live or args.reuse_live) and not slot.get("borrowed")
        if args.live or args.reuse_live:
            number, permit = admit(reg, stack, key, args.lease, args.wait, args.priority or "normal")
            if args.level and args.wait:
                with reg.locked(read_only=True):
                    _, slot = reg.find_lease(args.lease)
                    provisioning.guard(args, slot, environment(reg, path), env)
            if not supervised:
                prepare_live(reg, stack, key, path, env, launch, (), number, permit)
                descriptors.append(permit.fileno())
        if args.patch:
            from verification import patched_checkout

            path = stack.enter_context(patched_checkout(slot, reg.trees[str(path)], args.patch))
            env["PWD"] = str(path)
        if supervised:
            from guardian import supervise

            code = supervise(reg, args, env, key, launch, number, permit, running)
        else:
            code = subprocess.run(args.command, cwd=path, env=env, pass_fds=descriptors, check=False).returncode
            finish_stop()
            code = 128 - code if code < 0 else code  # Killed by a signal: what a shell reports.
        if preparing and code == 0:
            with reg.locked():
                _, slot = reg.find_lease(args.lease)
                after = environment(reg, path)
                if (after["fingerprint"] != before["fingerprint"]
                        or after["modified_inputs"] != before["modified_inputs"]):
                    raise Refused("setup inputs changed during preparation; not recorded")
                components.record(slot, after, args.prepare_part, env=env)
                if args.prepare:
                    slot["prepared"] = after["fingerprint"]
                reg.save()
    if args.release_on_success and not code:
        automatic_release(reg, args.lease, "the command succeeded")
    return code


def prewarm(reg, args):
    from npm_deps import (
        compatibility_key,
        compatible,
        provision,
        setup_inputs,
        validate_project,
    )

    if pressure(reg.root):
        raise Refused("low disk space; skipping prewarm")
    base = reg.resolved or default_base(reg)
    preserved(reg.root, base, prewarmed=True)
    summary = reg.committed(base, for_publication=True)
    fingerprint = summary["fingerprint"]
    if not {"package.json", "package-lock.json"}.issubset(summary["inputs"]):
        raise Refused("prewarm requires a committed root npm project")
    if args.count is not None and not 1 <= args.count <= pool_limit(reg.root):
        raise Refused(f"--count must be from 1 to the pool limit ({pool_limit(reg.root)})")
    with reg.locked():
        target = args.count or predicted(reg.history, fingerprint)
        lock = reserve(reg.home / "prewarm.lock")
        if not lock:
            raise Refused("another prewarm is running")
    with lock:
        seen, results = set(), []
        while len(results) < target:
            if pressure(reg.root):
                raise Refused("low disk space; stopping prewarm")
            with reg.locked():
                _, env = alignment.snapshot(reg)
                key, candidate, action, choice = choose(reg, summary, seen, env=env, npm=True)
                seen.add(key)
                previous = reg.slots.get(key)
                slot = dict(candidate, branch=None, owner=None, lease=None,
                            base=base, head=base, updated=int(time.time()))
                pending = reg.begin(key, slot, "prewarm", reclaim=choice.get("reclaim", ()))
            path = Path(slot["path"])
            before = None
            digest = None
            if previous:
                try:
                    with processes.guard_switch(reg, path):
                        idle(reg, key, previous)
                    before = reg.trees[str(path)]
                    modules = path / "node_modules"
                    if os.path.lexists(modules):
                        if setup_inputs(path)["fingerprint"] != fingerprint:
                            raise Refused("different setup")
                        validate_project(path, summary)
                        digest = compatibility_key(path, fingerprint)
                        if not compatible(slot, modules, digest):
                            raise Refused("incompatible or unknown dependency directory")
                except (Refused, OSError):
                    reg.finish(key, pending, previous)
                    continue
                except KeyboardInterrupt:
                    with uninterrupted():
                        reg.finish(key, pending, previous)
                    raise
            put_back = partial(undo, reg, key, pending, previous)
            with reg.switching(key, pending, previous, before, put_back):
                if action == "created":
                    create_worktree(reg, key, slot, base)
                elif before["HEAD"] != base:
                    git(path, "switch", "--quiet", "--no-overwrite-ignore", "--detach", base)
                    digest = None
                verify_switch(path, base)
            # The pending entry excludes other Twiggle agents while npm runs.
            # A clean failed install can return a cold slot; partial writes need review.
            reg.refresh_trees()
            reg.identify(key, slot)
            try:
                validate_project(path, summary)
                digest = digest or compatibility_key(path, fingerprint)
                running = reserve(reg.command_lock(key))
                if not running:
                    raise Refused("managed command running during prewarm")
                with running:
                    result = provision(reg.home, slot, running, summary, digest, target > 1,
                                       lambda path=path: verify_switch(path, base))
                reg.refresh_trees()
                idle(reg, key, slot)
            except (Refused, OSError, ValueError, KeyboardInterrupt) as error:
                with uninterrupted():
                    if os.path.lexists(path / "node_modules"):
                        explain(error, not_undone(reg, key, slot), reg.recovery(key, slot))
                    verify_switch(path, base)
                    reg.finish(key, pending, slot)
                raise
            reg.finish(key, pending, slot)
            results.append({"id": key, **result})
        reg.publish_inputs()
    return {"base": base, "target": target, "source": "explicit" if args.count else "recent demand",
            "worktrees": results}


def status(reg):
    rows = inventory(reg)
    pool = [row for row in rows if row["kind"] == "pool"]
    resources = budget(reg.root)
    waiting = queue(reg)
    for row in waiting:
        row["wait_s"] = round(time.monotonic() - row.pop("entered"), 2)
    return {"worktrees": rows, "pool": len(pool), "pool_limit": pool_limit(reg.root),
            "available": sum(row["state"] == "available" for row in pool),
            "live": sum("live" in row for row in rows), "live_limit": live_limit(reg.root),
            "resources": resources, "queue": waiting, "activity": reg.activity,
            "deps_totals": reg.totals, "low_disk": resources["pressure"]["disk"], "services": services.report(reg)}


def sample(reg, *, disk=False, port=None):
    with reg.locked(read_only=True):
        report = status(reg)
    processes.observe(report, reg.root, disk=disk, port=port)
    return report


def print_status(report):
    say(f"Twiggle   pool {report['pool']}/{report['pool_limit']}   "
          f"available {report['available']}   live {report['live']}/{report['live_limit']}")
    resources = report["resources"]
    signals = ", ".join(name for name, active in resources["pressure"].items() if active)
    say(f"Scheduled limit {resources['scheduled_limit']}   pressure: {signals or 'none detected'}   "
          f"queued {len(report['queue'])}")
    waiting = {item["id"]: item for item in report["queue"]}
    say(f"{'OWNER':<22} {'BRANCH':<30} {'STATE':<14} LOCATION")
    for row in report["worktrees"]:
        owner = row.get("owner") or row["kind"]
        branch = (row.get("branch") or "-").removeprefix("refs/heads/")
        state = row.get("agent", {}).get("state", row["state"])
        if row["state"] == "running":
            state = "live" if "live" in row else "running"
            if item := waiting.get(row["id"]):
                state = f"{item['priority']} {item['wait_s']:.0f}s"
        location = row.get("live", {}).get("url", row["path"])
        if "checked_out_branch" in row:
            location += f"  (reserved for {branch})"
            branch = row["checked_out_branch"]
        if row.get("live", {}).get("state") in ("orphaned", "stopping", "unattended"):
            state = row["live"]["state"]
        if "allocated_kib" in row:
            size = row["allocated_kib"]
            location += f"  [{size / 1024:.1f} MiB]" if size is not None else "  [disk unknown]"
        if "live" in row and not row["live"]["revision_matches"]:
            location += " (revision unverified)"
        agent = row.get("agent", {})
        if "events" in agent:
            location += " (hooks active)" if agent["events"] else " (no hook callbacks)"
        say(f"{owner:<22} {branch:<30} {state:<14} {location}")
    totals = report["deps_totals"]
    activity = report["activity"]
    say(f"Worktrees reused: {activity.get('reused', 0)}   released: {activity.get('released', 0)}   "
          f"component matches: {activity.get('matched', 0)}/{activity.get('requested', 0)}")
    say("npm requests: " + ", ".join(f"{totals.get(k, 0)} {k}" for k in ("installed", "restored", "reused")))
    state = report["services"]
    if state["held"] or state["pools"]:
        users = ", ".join(f"{kind}: {pool['users']} active, {pool['launches']} launches"
                          for kind, pool in state["pools"].items())
        say(f"Service reservations: {users or 'none'}" + (" (batch hold)" if state["held"] else ""))
    if report["low_disk"]:
        say("Low disk space: prewarming disabled")
    processes.display(report)


def doctor(reg, report):
    tools = {name: shutil.which(name) for name in ("node", "npm", "lsof", "ps", "du", "pnpm",
                                                   "yarn", "uv", "poetry", "docker")}
    hosts = {name: shutil.which(binary) for name, binary in agents.HOSTS.items()}
    scanner = processes.scanner()
    env = environment(reg, reg.root)
    issues = []
    if not any(hosts.values()):
        issues.append("no agent CLI found on PATH; use reserve-only or install a host")
    if "package-lock.json" in env["inputs"] and not (tools["node"] and tools["npm"]):
        issues.append("root npm lockfile found but node or npm is missing")
    if report["low_disk"]:
        issues.append("low disk space; review gc before prewarming")
    if not tools["lsof"]:
        issues.append("install lsof for TCP listener checks and safe removal")
    usage = report["usage"]
    if usage["scan"] != "ok":
        issues.append("incomplete process inventory; check status")
    if any(not p["managed"] for p in usage["processes"]):
        issues.append("unmanaged TCP listeners in checkout; inspect status before switching")
    if any(r.get("live", {}).get("state") in ("orphaned", "stopping", "unattended") for r in report["worktrees"]):
        issues.append("interrupted live command; check status before release")
    stuck = [shlex.quote(row["recover"]) for row in report["worktrees"] if "recover" in row]
    if stuck:
        issues.append(f"{len(stuck)} workspace{'s' if len(stuck) > 1 else ''} stuck after an interruption; in a "
                      f"separate terminal run twiggle recover {' or '.join(stuck[:3])}{' ...' if stuck[3:] else ''}")
    if any(row["state"] == "review" and "recover" not in row for row in report["worktrees"]):
        issues.append("inspect blocked worktrees before recovery")
    reclaimable = sum(row["state"] == "reclaimable" for row in report["worktrees"])
    if not report["available"] and report["pool"] - reclaimable >= report["pool_limit"]:
        issues.append("pool at capacity; check active leases")
    if any(row.get("agent", {}).get("state") == "interrupted" for row in report["worktrees"]):
        issues.append("interrupted agent; verify the host is closed before pause --closed")
    pools = report["services"]["pools"]
    if pools and not report["live"] and (not report["services"]["held"] or any(p["users"] for p in pools.values())):
        issues.append("service records without live commands; run services gc on the original Docker engine")
    return {"git": git(reg.root, "--version"), "python": sys.version.split()[0],
            "root": str(reg.root), "registry": str(reg.home), "host_executables": hosts,
            "tools": tools, "listener_scan": "lsof" if scanner not in (None, "proc") else scanner,
            "profile": env, "bytecode_cache": _bytecode.CACHE, "issues": issues}


def print_doctor(result, resources):
    issues = result["issues"]
    verdict = f"{len(issues)} issue{'s' if len(issues) != 1 else ''}" if issues else "No issues found"
    names = {"claude": "Claude Code", "codex": "Codex CLI", "codex-app": "Codex App", "opencode": "OpenCode"}
    hosts = [names[key] for key, path in result["host_executables"].items() if path]
    tools = [key for key, path in result["tools"].items() if path]
    profile = result["profile"]
    scopes = [key for key in profile["component_fingerprints"] if ":" in key]
    pressure = [name for name, active in resources["pressure"].items() if active]

    say(f"Twiggle doctor   {verdict}")
    say(f"Repository   {result['root']}")
    say(f"Runtime      Git {result['git'].removeprefix('git version ')}  ·  Python {result['python']}")
    say(f"Agents       {', '.join(hosts) or 'None found'}")
    say(f"Tools        {', '.join(tools) or 'None found'}")
    say(f"Detected     {', '.join(profile['detected']) or 'No recognized setup files'}")
    if scopes:
        extra = f" (+{len(scopes) - 4} more)" if len(scopes) > 4 else ""
        say(f"Scopes       {', '.join(scopes[:4])}{extra}")
    if profile["modified_inputs"]:
        say(f"Setup        Uncommitted setup files: {len(profile['modified_inputs'])}")
    if pressure:
        say(f"Scheduling   {resources['scheduled_limit']}/{resources['live_limit']} live slots for queued commands"
              f" ({', '.join(pressure)} pressure)")
    if issues:
        say()  # The trusted blank line is printed apart: say() escapes every newline it is given.
        say("Needs attention:")
        for issue in issues:
            say(f"  - {issue}")


MOVES = ("work", "acquire", "release", "recover", "gc", "prewarm")  # Commands that move workspaces.
exit_signal = signal.SIGINT
directory = "."  # As given to -C, for the commands an error suggests.


def stop_early(number, frame):
    global exit_signal
    exit_signal = number
    raise KeyboardInterrupt


def main():
    global directory
    from integration import capture_private, child_policy

    capture_private()  # Before any child process, hook or setup command can start.
    shell_jump = os.environ.pop("TWIGGLE_SHELL_JUMP", None) == "1"
    if shell_jump:
        os.set_inheritable(3, False)
    from cli_args import build_parser

    parser, commands = build_parser(__doc__)
    args = parser.parse_args()
    directory = args.directory
    args.host_env = child_policy(restricted=args.restricted_env, extra=args.pass_env,
                                 launching=args.action in ("start", "resume"))
    if args.action == "help":
        (commands.choices[args.topic] if args.topic else parser).print_help()
        return 0
    if args.brief and args.action:
        parser.error("use --brief without a command")
    if args.action in (None, "ui") and args.timings:
        parser.error("use --timings status for a single dashboard sample")
    if args.action is None:
        from welcome import show

        try:
            selected = show(args.directory, prompt=not args.brief)
        except KeyboardInterrupt:
            print("\n└  Cancelled")
            return 130
        if not selected:
            return 0
        args = parser.parse_args([f"-C{args.directory}", *selected.split()])
    if args.action in ("path", "cd", "ui"):
        from navigation import resolve as destination
        from shell_navigation import jump

        try:
            if args.action == "ui":
                from dashboard import open_ui

                path = open_ui(args.directory, sample, doctor)
            elif args.action == "cd" and args.target == "-":
                path = os.getenv("OLDPWD", "")
                if not path.isprintable() or not os.path.isabs(path) or not os.path.isdir(path):
                    raise Refused("previous directory unavailable")
            else:
                path = destination(Registry(args.directory), args.target, pick=args.action == "cd")
        except KeyboardInterrupt:
            return 130
        if args.action == "path":
            print(path)
        elif path:
            jump(path, shell_jump)
        return 0
    if args.timings:
        from timings import enable

        enable(args.action)
    if args.action == "mcp":
        from mcp_server import serve

        return serve(args.directory)
    if args.action == "demo":
        from demo import demonstrate

        demonstrate(Path(__file__).resolve())
        return 0
    if args.action == "setup":
        if args.shell:
            import shell_navigation

            return shell_navigation.setup(args)
        from integration import has_codex, setup

        paths = setup(check=args.check, remove=args.remove, allow=args.permissions)
        for path, installed in paths.items():
            state = "Update" if installed is None else "Ready" if installed else "Absent"
            print(f"{state:<8} {path}")
        if None in paths.values():
            print("Run twiggle setup to update the existing personal rules, then open a fresh chat.")
        if not args.remove and not has_codex(Path.home() / ".codex"):
            print("Codex not found, so its instructions were left out. Run twiggle setup again if you install it.")
        if all(paths.values()):
            print("Open a new chat after running twiggle enable in a chosen clone.")
        return int(args.check and not all(paths.values()))
    if args.action == "sync" and args.dry_run:
        os.environ.update(GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
    if args.action == "preflight":
        os.environ["GIT_NO_LAZY_FETCH"] = "1"
        if args.lease is not None and args.fresh:
            parser.error("--fresh cannot select a different workspace with --lease")
    if args.action in MOVES:
        # A harness that times out or a closed terminal gets the same rollback as Ctrl-C.
        for name in STOPS[1:]:
            if signal.getsignal(name) != signal.SIG_IGN:
                signal.signal(name, stop_early)
    base = "HEAD" if args.action == "inspect" else getattr(args, "base", None)
    reg = Registry(args.directory, base)
    if args.action in ("plan", "preflight") and reg.resolved is None and getattr(args, "lease", None) is None:
        reg.resolved, _ = default_branch(reg.root)  # Where `work` would start.
    if args.action == "settings":
        from settings import configure

        try:
            return configure(reg, args, parser)
        except KeyboardInterrupt:
            return 130
    if args.action == "sync":
        from dependency_sync import dispatch

        return dispatch(reg, args)
    if args.action == "current":
        # The original chat can retrieve its handle to reconcile a killed sync.
        reg.recovering_sync = True
    if getattr(args, "lease", None) is not None:
        if args.lease.startswith("@chat-"):
            from integration import resolve_chat

            args.lease = resolve_chat(reg, args.lease)
        else:
            args.lease = agents.resolve_ticket(reg, args.lease)
    if args.action == "start":
        result = agents.start(reg, args, acquire, agent_release)
        if isinstance(result, int):
            return result
        print(json.dumps(result, indent=2))
        return 0
    if args.action == "resume":
        return agents.launch(reg, args.lease, args, agent_release)
    if args.action == "pause":
        print(json.dumps(agents.pause(reg, args.lease), indent=2))
        return 0
    if args.action == "run":
        return run(reg, args)
    if args.action == "services":
        if args.idle_seconds is not None and (args.operation != "hold" or not 1 <= args.idle_seconds <= 86400):
            raise Refused("--idle-seconds requires hold and 1 to 86400 seconds")
        if args.operation == "hold":
            services.hold(reg, args.idle_seconds)
        else:
            print(json.dumps(services.collect(reg), indent=2))
        return 0
    if args.action == "deps":
        from npm_deps import prepare

        print(json.dumps(prepare(reg, args.lease, args.strategy), indent=2))
        return 0
    if args.action == "preflight":
        import preflight

        output = preflight.report(reg, args, reusable)
        if not args.json:
            preflight.display(output, args.explain)
            return 0
    elif args.action == "align":
        output = alignment.manage(reg, args)
    elif args.action == "sensitive":
        import sensitive

        output = sensitive.manage(reg, args)
    elif args.action == "outputs":
        import archives

        if args.operation == "list":
            with reg.locked(read_only=True):
                output = archives.listing(reg)
        else:
            with reg.locked(read_only=not args.apply):
                output = archives.prune(reg, args.older_than, args.apply)
    elif args.action == "routes":
        import routing

        output = routing.manage(reg, args)
    elif args.action == "adopt":
        from adoption import adopt

        output = adopt(reg, args)
    elif args.action == "plan":
        output = classify(args.task, reg.committed(reg.resolved))
    elif args.action in ("enable", "disable"):
        from integration import configure

        output = configure(reg, args.action == "enable")
    elif args.action == "work":
        from integration import work

        output = work(reg, args, acquire, check)
    elif args.action == "current":
        from integration import current

        output = current(reg, args.branch, list_all=args.all)
    elif args.action == "recover":
        from integration import recover

        output = recover(reg, args.branch, release, recover_interrupted)
    elif args.action == "stop":
        output = stop_live(reg, args.lease)
    elif args.action == "acquire":
        output = acquire(reg, args)
    elif args.action == "release":
        output = release(reg, args.lease)
    elif args.action == "prewarm":
        output = prewarm(reg, args)
    elif args.action == "gc" and args.remove:
        output = remove(reg, args.remove)
    elif args.action in ("status", "doctor"):
        port = getattr(args, "port", None)
        if port is not None and not 1 <= port <= 65535:
            raise Refused("expected a TCP port from 1 to 65535")
        report = sample(reg, disk=getattr(args, "disk", False), port=port)
        if args.action == "doctor":
            output = doctor(reg, report)
            if not args.json:
                print_doctor(output, report["resources"])
                return 0
        elif args.json:
            output = report
        else:
            print_status(report)
            return 0
    else:
        with reg.locked(read_only=True):
            if args.action == "inspect":
                output = inspect(reg)
            elif args.action == "check":
                output = check(reg, args.lease)
            else:
                plan = retirement(reg.slots, pressure(reg.root), pool_limit(reg.root))
                if not args.apply:
                    rows = inventory(reg, cleanup=True)
                    for row in rows:
                        if row["state"] == "removable" and row["id"] in plan:
                            row["retire_reason"] = plan[row["id"]]
                    output = {"dry_run": True, "worktrees": rows}
                    try:
                        found = leftovers.find(reg)
                    except (OSError, Refused) as error:
                        found = {"error": str(error)}
                    if any(found.values()):
                        output["leftovers"] = found
        if args.action == "gc" and args.apply:
            output = collect(reg, plan)
            try:
                with reg.locked(load=False):
                    cleared, kept = leftovers.remove(reg)
            except (OSError, Refused) as error:
                # The workspace removals above already happened: keep their report.
                cleared, kept = [], [{"leftover": "scan", "reason": str(error)}]
            if cleared:
                output["removed_leftovers"] = cleared
            output["skipped"].extend(kept)
    if hasattr(args, "json") and args.action in ("enable", "disable", "work", "release", "recover"):
        import receipts

        if receipts.readable(args):
            receipts.show(args.action, output)
            return 0
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Refused, OSError, ValueError, KeyError) as error:
        complain(error, directory)
        sys.exit(1)
    except KeyboardInterrupt as error:
        print(f"twiggle: interrupted{f'. {error}' if str(error) else ''}", file=sys.stderr)
        sys.exit(128 + exit_signal)
