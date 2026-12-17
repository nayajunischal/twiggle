#!/usr/bin/env -S python3 -EBS
"""Twiggle: reusable Git workspaces for parallel coding agents."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path


def _bytecode_cache():
    """-B keeps the skill tree clean. Cache compiled modules privately instead,
    so each short-lived command does not recompile the whole CLI."""
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    cache = base / "twiggle" / f"pycache-{sys.version_info[0]}.{sys.version_info[1]}"
    try:
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = cache.lstat()
    except OSError:
        return
    # Never load bytecode another account could have written.
    if cache.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return
    sys.pycache_prefix = str(cache)
    sys.dont_write_bytecode = False


_bytecode_cache()

import agents
import alignment
import components
import processes
import provisioning
import selection
import services
from discovery import (
    Refused,
    changes,
    describe,
    git,
    kind_of,
    preserved,
    profile,
    validate_checkout,
    verify_switch,
)
from orchestration import budget, classify
from policy import live_limit, pool_limit, predicted, pressure, retirement
from registry import Registry, reserve, write_json
from runtime import (
    PRIORITIES,
    admit,
    discover_live,
    launch_key,
    prepare_live,
    queue,
    reuse_live,
    stop_live,
)


def resolve(root, ref):
    return git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")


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
                git(root, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
                    "origin", "+HEAD:refs/twiggle/base")
                write_json(stamp, {"generation": secrets.token_hex(8)})
            return resolve(root, "refs/twiggle/base")
    for name in ("main", "master"):
        if git(root, "branch", "--list", name):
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


def idle(reg, key, slot, removing=False):
    if slot.get("lease") or slot.get("borrowed"):
        raise Refused("reserved or borrowed checkout")
    info = reg.identify(key, slot, check_idle=True)
    path = Path(slot["path"])
    if reg.busy(key) or reg.host_busy(key):
        raise Refused("a managed command is still running")
    managed = False
    if removing and slot.get("npm_stamp"):
        from snapshots import directory_stamp

        modules = path / "node_modules"
        if (modules.is_symlink() or not modules.is_dir() or modules.stat().st_ino != slot["npm_inode"]
                or directory_stamp(modules) != slot["npm_stamp"]):
            raise Refused("managed dependencies changed; inspect before removal")
        managed = True
    validate_checkout(path, info, pooled=True, removing=removing, verified_gitdir=slot["gitdir"],
                      managed_npm=managed)
    return path


def reusable(reg, key, slot, cold):
    path = idle(reg, key, slot)
    if not cold and slot.get("npm_key"):
        modules = path / "node_modules"
        if (modules.is_symlink() or not modules.is_dir()
                or modules.stat().st_ino != slot.get("npm_inode")):
            raise Refused("dependency directory replaced")
    return path


def inventory(reg, cleanup=False):
    def inspect_slot(key):
        slot = reg.slots[key]
        row = {name: slot.get(name) for name in ("path", "branch", "owner", "updated")}
        row.update(id=key, kind="borrowed" if slot.get("borrowed") else "pool")
        row["recorded_components"] = sorted(slot.get("components", {}))
        try:
            if slot.get("lease"):
                reg.find_lease(slot["lease"])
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
        except (Refused, OSError) as error:
            row.update(state="review", reason=str(error))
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
            raise Refused("checkout already registered; use its lease")
        key = secrets.token_hex(8)
        return key, {"path": path, "borrowed": True}, "handoff", {
            "id": key, "action": "handoff", "reason": "explicit handoff", "candidates": {}}

    choice = selection.pick(reg.slots, summary, skipped, env=env, cold=cold, fresh=fresh, needs=needs,
                            npm=npm, explain=explain, capacity=pool_limit(reg.root))
    if choice["action"] == "reuse":
        key = choice["id"]
        return key, reg.slots[key], "reused", choice
    if choice["action"] == "blocked":
        raise Refused("pool full; inspect reservations and review blocked slots")
    key = secrets.token_hex(8)
    repo_id = hashlib.sha256(os.fsencode(reg.home)).hexdigest()[:12]
    parent = reg.primary.parent / f".{reg.home.name}-{repo_id}"
    parent.mkdir(mode=0o700, exist_ok=True)
    path = parent / key
    if parent.is_symlink() or os.path.lexists(path):
        raise Refused("pool location is occupied or linked")
    return key, {"path": str(path)}, "created", dict(choice, id=key)


def create_worktree(reg, key, slot, base, branch=None):
    flags = ["--no-track", "-b", branch] if branch else ["--detach"]
    path = Path(slot["path"])
    # Git can see a peer's empty commondir *after* creating our branch.
    # Serialize only registration, not file population or checkout hooks.
    with (reg.home / "register.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for attempt in range(3):
            try:
                git(reg.root, "worktree", "add", "--no-checkout", *flags, str(path), base)
                break
            except Refused as error:
                # A non-Twiggle peer may be registering a checkout too. Never
                # replay a transition that left a path or a branch behind.
                transient = str(error).endswith(("/commondir: No such file or directory",
                                                 "/commondir: Undefined error: 0"))
                if (attempt == 2 or not transient or os.path.lexists(path)
                        or (branch and git(reg.root, "branch", "--list", branch))):
                    raise
                time.sleep(0.025 * (attempt + 1))
    git(path, "checkout", "--no-overwrite-ignore")
    gitdir = Path(git(path, "rev-parse", "--absolute-git-dir"))
    (gitdir / f"{reg.home.name}-id").write_text(key)
    slot["gitdir"] = str(gitdir)


def acquire(reg, args):
    branch = args.branch
    if git(reg.root, "check-ref-format", "--branch", branch) != branch:
        raise Refused("use a literal new branch name")
    # switch -c and worktree add -b atomically reject existing branches.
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
                    raise Refused("primary checkout already leased; check the existing reservation")
                if not args.parallel and bound_slots(reg, args.chat_identity):
                    raise Refused("this chat already has a reservation; run twiggle current --all. "
                                  "Only for a new independent task, use work HOST BRANCH --parallel")
            if any(s.get("lease") and s["branch"] == branch for s in reg.slots.values()):
                raise Refused("task branch is already reserved")
            if any(s.get("lease") == token for s in reg.slots.values()):
                raise Refused("preset lease is already in use")
            unset, child_env = alignment.snapshot(reg)
            key, candidate, action, choice = choose(
                reg, summary, skipped, env=child_env, handoff=args.handoff, cold=args.cold, fresh=args.fresh,
                needs=needs, npm=getattr(args, "npm", False), explain=args.explain)
            previous = reg.slots.get(key)
            slot = dict(candidate, branch=branch, owner=args.owner, lease=token, source=args.action,
                          updated=int(time.time()), base=base, setup=fingerprint, cold=args.cold, needs=needs)
            slot.pop("chat", None)
            if args.action == "work" and args.chat_identity:
                slot["chat"] = binding(token, args.chat_identity)
            if args.action == "start":
                slot["agent"] = args.agent
            pending = reg.begin(key, slot, "acquire")
        path = Path(slot["path"])
        try:
            before = None
            if action == "reused":
                with processes.guard_switch(reg, path):
                    reusable(reg, key, previous, args.cold)
                before = reg.trees[str(path)]
            elif action == "handoff":
                with processes.guard_switch(reg, path):
                    before = reg.trees.get(str(path))
                    validate_checkout(path, before, pooled=False)
                slot.update(original_branch=before.get("branch"), original_head=before["HEAD"])
                # Persist restoration details before touching a borrowed checkout.
                updated = dict(slot, pending="acquire")
                reg.finish(key, pending, updated)
                pending = updated
            break
        except (Refused, OSError) as error:
            reg.finish(key, pending, previous)
            if action != "reused":
                raise
            # Never copy a Git diagnostic, path, process ID or port into a receipt.
            skipped[key] = ("active listener" if str(error).startswith("TCP listener in this checkout")
                            else "checkout needs review")

    with reg.switching(key, pending, previous, before):
        if action == "created":
            create_worktree(reg, key, slot, base, branch)
        else:
            git(path, "switch", "--no-overwrite-ignore", "--no-track", "-c", branch, base)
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
    reg.finish(key, pending, slot, counts=counts)
    return {"action": action, "id": key, "path": str(path), "lease": token,
            "branch": branch, "base": base, "profile": env, "plan": plan, "python_alignment": unset, **report}


def check(reg, token):
    key, slot = reg.find_lease(token)
    unset, child_env = alignment.snapshot(reg)
    env = environment(reg, Path(slot["path"]), head=reg.trees[slot["path"]]["HEAD"])
    running = reg.busy(key)
    return {"id": key, "path": slot["path"], "branch": slot["branch"], "profile": env,
            "agent": agents.public_state(reg, key, slot),
            **components.report(slot, env, child_env), "python_alignment": unset, "running": running,
            "live": discover_live(reg, key, slot) if running else None}


def release(reg, token):
    try:
        return _release(reg, token)
    except Refused as error:
        raise Refused(f"{error}\nRelease troubleshooting: twiggle release --help") from error


def _release(reg, token):
    with reg.locked():
        key, slot = reg.lookup(token)
        if reg.host_busy(key) or slot.get("agent", {}).get("state", "paused") != "paused":
            raise Refused("agent attached; close the host first, then use pause --closed if needed")
        if reg.busy(key):
            raise Refused("a managed command is still running")
        pending = reg.begin(key, slot, "release")
    path = Path(slot["path"])
    borrowed = slot.get("borrowed")
    original = slot.get("original_branch")
    outputs = []
    sensitive_files = []
    backups = []
    archived = None
    try:
        with processes.guard_switch(reg, path):
            info = reg.confirm_branch(key, slot)
            validate_checkout(path, info, pooled=not borrowed, verified_gitdir=slot["gitdir"],
                              explain_ignored=True, outputs=outputs, sensitive_files=sensitive_files)
        if original and resolve(path, original) != slot["original_head"]:
            raise Refused("original branch moved; inspect before restoring")
        if sensitive_files:
            from sensitive import preserve

            backups = preserve(reg, path, sensitive_files, info["HEAD"],
                               origin={"branch": slot["branch"], "workspace": key})
            # Automatic releases return no receipt: this line is the caller's own record.
            print(f"twiggle: private backups saved for branch {slot['branch']!a}: {', '.join(backups)}; "
                  "see twiggle sensitive list", file=sys.stderr)
        if outputs:
            from artifacts import archive

            archived = archive(reg.home, path, outputs, info["HEAD"])
            # Also visible for implicit releases and a subsequent failed Git switch.
            print(f"twiggle: preserved ignored outputs at {str(archived)!a}", file=sys.stderr)
        if outputs or sensitive_files:
            validate_checkout(path, info, pooled=True, verified_gitdir=slot["gitdir"], explain_ignored=True)
    except (Refused, OSError) as error:
        reg.finish(key, pending, slot)
        if backups:
            raise Refused(f"{error}; approved environment files were already moved to private backups "
                          f"({', '.join(backups)}). Check twiggle sensitive list before retrying") from error
        raise
    with reg.switching(key, pending, slot, info):
        if original:
            git(path, "switch", "--no-overwrite-ignore", "--no-guess",
                original.removeprefix("refs/heads/"))
        else:
            git(path, "switch", "--no-overwrite-ignore", "--detach",
                slot.get("original_head", info["HEAD"]))
        verify_switch(path, slot.get("original_head", info["HEAD"]),
                      original.removeprefix("refs/heads/") if original else None)
    agent = slot.pop("agent", None)
    if not borrowed:
        slot.update(lease=None, owner=None, updated=int(time.time()), head=info["HEAD"])
        slot.pop("source", None)
        slot.pop("chat", None)
        slot.pop("needs", None)
        slot.pop("npm_used", None)
    reg.finish(key, pending, None if borrowed else slot, counts={"released": 1})
    result = {"action": "restored" if borrowed else "released", "id": key,
              "branch": slot["branch"], "commit": info["HEAD"]}
    if archived:
        result["output_archive"] = str(archived)
    if backups:
        result["sensitive_backups"] = backups
    if agent:
        try:
            agents.ticket_path(reg, agent["ticket"]).unlink(missing_ok=True)
        except OSError:
            result["warning"] = "obsolete ticket could not be removed; the lease has expired"
    if not borrowed:
        # Never make a successful release look failed because optional maintenance failed.
        try:
            plan = retirement(reg.slots, pressure(reg.root), pool_limit(reg.root))
            if plan:
                result["cleanup"] = collect(reg, plan, limit=1)
        except (OSError, Refused, ValueError, KeyError) as error:
            result["cleanup"] = {"skipped": str(error)}
    return result


def mcp_hold():
    from integration import session_value

    own = session_value("TWIGGLE_MCP_HOLD")
    return own if own and re.fullmatch(r"run-[0-9a-f]{16}", own) else None


def run_gate(reg, stem):
    """`twiggle mcp` publishes this command's process group before anything
    may run, so a failure to record it can never leave the command unsupervised.
    Waits without holding any lock; the stem is unique across slots."""
    deadline = time.monotonic() + 30
    while True:
        for marker in (reg.home / "holds").glob(f"*/{stem}.pgid"):
            try:
                if marker.read_text() == str(os.getpgrp()):
                    return
            except FileNotFoundError:
                pass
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
                launch = launch_key(args.lease, args.command, env, args.services)
                if args.mapping:
                    launch = launch_key(launch, args.route_check, args.mapping)
            running = reserve(reg.command_lock(key))
            if not running:
                if args.reuse_live:
                    print(json.dumps(reuse_live(reg, key, slot, launch), indent=2))
                    return 0
                raise Refused("another command is running in this workspace")
            descriptors.append(stack.enter_context(running).fileno())
            states = reg.holds(key, own=mcp_hold())
            if "active" in states.values():
                raise Refused("a process from an earlier command is still running in this workspace; "
                              "wait for it to exit (twiggle status shows the workspace as running)")
            if states:
                raise Refused("an earlier command's output relay stopped unexpectedly; after making sure none "
                              "of its processes still run, recover the workspace with twiggle recover BRANCH")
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


def agent_release(reg, token):
    automatic_release(reg, token, "the agent session ended successfully")


def automatic_release(reg, token, outcome):
    """Release after success; a failure must not read as a failed command."""
    try:
        release(reg, token)
    except (Refused, OSError) as error:
        raise Refused(f"{outcome}, but releasing the workspace afterwards failed, so it stays reserved. "
                      "Do not run it again: fix the cause below, then retry only "
                      f"`twiggle release LEASE`.\n{error}") from error


def remove(reg, key, automatic=False):
    with reg.locked():
        if key not in reg.slots:
            raise Refused("unknown pool ID")
        slot = reg.slots[key]
        if slot.get("lease") or slot.get("borrowed") or slot.get("pending"):
            raise Refused("reserved or borrowed checkout")
        if automatic and key not in retirement(reg.slots, pressure(reg.root), pool_limit(reg.root)):
            raise Refused("retention changed")
        pending = reg.begin(key, slot, "remove")
    try:
        path = idle(reg, key, slot, removing=True)
        if Path.cwd().is_relative_to(path) or reg.root == path:
            raise Refused("run cleanup from outside the selected workspace")
        if not shutil.which("lsof"):
            raise Refused("cannot check for open files: install lsof")
        probe = subprocess.run(["lsof", "-nP", "-t", "+D", str(path)], capture_output=True, check=False)
        if probe.returncode != 1 or probe.stdout or probe.stderr:
            raise Refused("open files or uncertain process ownership; skipping removal")
        # lsof can be slow. Recheck the checkout and dependency stamp after the walk.
        reg.refresh_trees()
        idle(reg, key, slot, removing=True)
    except (Refused, OSError):
        reg.finish(key, pending, slot)
        raise
    with reg.switching(key, pending, slot, reg.trees[str(path)]):
        git(reg.root, "worktree", "remove", str(path))
    reg.finish(key, pending, None)
    reg.command_lock(key).unlink(missing_ok=True)
    reg.host_lock(key).unlink(missing_ok=True)
    return {"action": "removed", "id": key, "path": str(path)}


def collect(reg, plan, limit=None):
    removed, skipped = [], []
    for key, reason in list(plan.items())[:limit]:
        try:
            removed.append({**remove(reg, key, automatic=True), "reason": reason})
        except (Refused, OSError) as error:
            skipped.append({"id": key, "reason": str(error)})
    return {"dry_run": False, "removed": removed, "skipped": skipped}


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
                key, candidate, action, _ = choose(reg, summary, seen, env=env, npm=True)
                seen.add(key)
                previous = reg.slots.get(key)
                slot = dict(candidate, branch=None, owner=None, lease=None,
                            base=base, head=base, updated=int(time.time()))
                pending = reg.begin(key, slot, "prewarm")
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
            with reg.switching(key, pending, previous, before):
                if action == "created":
                    create_worktree(reg, key, slot, base)
                elif before["HEAD"] != base:
                    git(path, "switch", "--no-overwrite-ignore", "--detach", base)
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
            except (Refused, OSError, ValueError):
                if not os.path.lexists(path / "node_modules"):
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
    print(f"Twiggle   pool {report['pool']}/{report['pool_limit']}   "
          f"available {report['available']}   live {report['live']}/{report['live_limit']}")
    resources = report["resources"]
    signals = ", ".join(name for name, active in resources["pressure"].items() if active)
    print(f"Scheduled limit {resources['scheduled_limit']}   pressure: {signals or 'none detected'}   "
          f"queued {len(report['queue'])}")
    waiting = {item["id"]: item for item in report["queue"]}
    print(f"{'OWNER':<22} {'BRANCH':<30} {'STATE':<14} LOCATION")
    for row in report["worktrees"]:
        owner = row.get("owner") or row["kind"]
        branch = (row.get("branch") or "-").removeprefix("refs/heads/")
        state = row.get("agent", {}).get("state", row["state"])
        if row["state"] == "running":
            state = "live" if "live" in row else "running"
            if item := waiting.get(row["id"]):
                state = f"{item['priority']} {item['wait_s']:.0f}s"
        location = row.get("live", {}).get("url", row["path"])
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
        print(f"{owner:<22} {branch:<30} {state:<14} {location}")
    totals = report["deps_totals"]
    activity = report["activity"]
    print(f"Worktrees reused: {activity.get('reused', 0)}   released: {activity.get('released', 0)}   "
          f"component matches: {activity.get('matched', 0)}/{activity.get('requested', 0)}")
    print("npm requests: " + ", ".join(f"{totals.get(k, 0)} {k}" for k in ("installed", "restored", "reused")))
    state = report["services"]
    if state["held"] or state["pools"]:
        users = ", ".join(f"{kind}: {pool['users']} active, {pool['launches']} launches"
                          for kind, pool in state["pools"].items())
        print(f"Service reservations: {users or 'none'}" + (" (batch hold)" if state["held"] else ""))
    if report["low_disk"]:
        print("Low disk space: prewarming disabled")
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
    if any(row["state"] == "review" for row in report["worktrees"]):
        issues.append("inspect blocked worktrees before recovery")
    if not report["available"] and report["pool"] >= report["pool_limit"]:
        issues.append("pool at capacity; check active leases")
    if any(row.get("agent", {}).get("state") == "interrupted" for row in report["worktrees"]):
        issues.append("interrupted agent; verify the host is closed before pause --closed")
    pools = report["services"]["pools"]
    if pools and not report["live"] and (not report["services"]["held"] or any(p["users"] for p in pools.values())):
        issues.append("service records without live commands; run services gc on the original Docker engine")
    return {"git": git(reg.root, "--version"), "python": sys.version.split()[0],
            "root": str(reg.root), "registry": str(reg.home), "host_executables": hosts,
            "tools": tools, "listener_scan": "lsof" if scanner not in (None, "proc") else scanner,
            "profile": env, "issues": issues}


def print_doctor(result, resources):
    issues = result["issues"]
    verdict = f"{len(issues)} issue{'s' if len(issues) != 1 else ''}" if issues else "No issues found"
    names = {"claude": "Claude Code", "codex": "Codex CLI", "codex-app": "Codex App", "opencode": "OpenCode"}
    hosts = [names[key] for key, path in result["host_executables"].items() if path]
    tools = [key for key, path in result["tools"].items() if path]
    profile = result["profile"]
    scopes = [key for key in profile["component_fingerprints"] if ":" in key]
    pressure = [name for name, active in resources["pressure"].items() if active]

    print(f"Twiggle doctor   {verdict}")
    print(f"Repository   {result['root']}")
    print(f"Runtime      Git {result['git'].removeprefix('git version ')}  ·  Python {result['python']}")
    print(f"Agents       {', '.join(hosts) or 'None found'}")
    print(f"Tools        {', '.join(tools) or 'None found'}")
    print(f"Detected     {', '.join(profile['detected']) or 'No recognized setup files'}")
    if scopes:
        extra = f" (+{len(scopes) - 4} more)" if len(scopes) > 4 else ""
        print(f"Scopes       {', '.join(scopes[:4])}{extra}")
    if profile["modified_inputs"]:
        print(f"Setup        Uncommitted setup files: {len(profile['modified_inputs'])}")
    if pressure:
        print(f"Scheduling   {resources['scheduled_limit']}/{resources['live_limit']} live slots for queued commands"
              f" ({', '.join(pressure)} pressure)")
    if issues:
        print("\nNeeds attention:")
        for issue in issues:
            print(f"  - {issue}")


def allocation_options(group):
    group.add_argument("--cold", action="store_true", help="prefer unprepared slots for source-only work")
    group.add_argument("--needs", type=components.needs, help="prefer components, e.g. node:apps/web,python:api")
    group.add_argument("--fresh", action="store_true", help="require a new slot without reusing files")


def main():
    from integration import capture_private

    capture_private()  # Before any child process, hook or setup command can start.
    parser = argparse.ArgumentParser(prog="twiggle", description=__doc__,
                                     epilog="Blocked release or ignored files? Run twiggle release --help.")
    # Python 3.14 otherwise chooses fixed foreground colors for command names in help.
    if hasattr(parser, "color"):
        parser.color = False
    parser.add_argument("-C", dest="directory", default=".", help="target Git checkout")
    parser.add_argument("--brief", action="store_true", help="print the overview without waiting for input")
    parser.add_argument("--timings", action="store_true", help="report command, child and lock timings on stderr")
    commands = parser.add_subparsers(dest="action")
    commands.add_parser("demo", help="try two tasks in a disposable offline repository")
    commands.add_parser("ui", help="open the interactive terminal dashboard")
    commands.add_parser("mcp", help="serve workspace tools to MCP clients over stdio")
    setup = commands.add_parser("setup", help="link the skill and install conditional personal agent instructions")
    setup_mode = setup.add_mutually_exclusive_group()
    setup_mode.add_argument("--check", action="store_true", help="show installation status without changes")
    setup_mode.add_argument("--remove", action="store_true", help="remove this installation's links and rules")
    setup.add_argument("--permissions", action="store_true",
                       help="also allow Twiggle's read-only and lease commands in Claude Code without prompts")
    commands.add_parser("enable", help="use Twiggle for coding chats in this clone")
    commands.add_parser("disable", help="turn off automatic chat routing in this clone")
    sensitive_parser = commands.add_parser(
        "sensitive", help="manage private backups of approved ignored .env files",
        description="Opt in exact ignored .env paths for private backups on release. "
        "File contents are never read. Manage from the primary checkout.")
    custody = sensitive_parser.add_subparsers(dest="operation", required=True)
    custody.add_parser("show", help="show this clone's approved paths")
    custody.add_parser("set", help="replace approved paths, e.g. .env app/.env.local").add_argument(
        "paths", nargs="+", metavar="PATH")
    custody.add_parser("disable", help="stop future backups; keep existing files")
    custody.add_parser("list", help="list backup IDs, original paths and disk usage")
    custody.add_parser("restore", help="move one backup into a new private recovery folder").add_argument("id")
    delete = custody.add_parser("delete", help="permanently remove one backup after review")
    delete.add_argument("id")
    delete.add_argument("--confirm", required=True, metavar="ID", help="repeat the exact backup ID")
    align = commands.add_parser("align", help="manage clone-local Python environment alignment",
                                description="Omit approved inherited names from checks and commands in this clone.")
    policy = align.add_subparsers(dest="operation", required=True)
    policy.add_parser("show", help="show the approved names without their values")
    policy.add_parser("remove", help="restore inherited settings")
    policy.add_parser("set", help="replace the approved list").add_argument(
        "names", nargs="+", metavar="NAME", help="PYTHONPATH and/or PYENV_ROOT (names only)")
    current_parser = commands.add_parser("current", help="find this chat's reservation or list --all")
    lookup = current_parser.add_mutually_exclusive_group()
    lookup.add_argument("branch", nargs="?", help="exact task branch in this chat")
    lookup.add_argument("--all", action="store_true", help="list this chat's private receipts")
    recovery = commands.add_parser("recover", help="interactively release a closed chat's lost reservation")
    recovery.add_argument("branch", nargs="?", help="exact task branch; required for multiple reservations")
    work = commands.add_parser("work", help="reserve a workspace for an existing chat in an enabled clone")
    work.add_argument("host", choices=(*agents.HOSTS, "mcp"))
    work.add_argument("branch", help="new task branch")
    work.add_argument("--base", default="HEAD", help="local starting revision (default: HEAD)")
    work.add_argument("--task", help="short non-sensitive setup hint")
    work.add_argument("--compact", action="store_true", help="short receipt with a chat-bound handle when available")
    work.add_argument("--parallel", action="store_true",
                      help="reserve an independent task in the same identified chat; implies --compact")
    work.add_argument("--explain", action="store_true", help="include candidate rankings in the receipt")
    allocation_options(work.add_mutually_exclusive_group())
    work.set_defaults(handoff=False)
    commands.add_parser("inspect", help="read-only inventory and environment discovery")
    planner = commands.add_parser("plan", help="preview a task allocation without reserving or installing")
    planner.add_argument("task")
    planner.add_argument("--base", default="HEAD", help="local revision, default HEAD")
    preview = commands.add_parser("preflight", help="estimate workspace reuse, setup and preview blockers without changes")
    preview.add_argument("task", nargs="?", default="", help="optional short, non-sensitive task hint")
    target = preview.add_mutually_exclusive_group()
    target.add_argument("--base", help="local revision for a new workspace (default HEAD)")
    target.add_argument("--lease", help="inspect an existing reservation instead of selecting a workspace")
    allocation_options(preview.add_mutually_exclusive_group())
    preview.add_argument("--live", action="store_true", help="check preview capacity and service isolation")
    preview.add_argument("--level", choices=provisioning.LEVELS, help="assess only the requested resource level")
    preview.add_argument("--isolated", action="store_true", help="caller verified application routing for named services")
    preview.add_argument("--routes", metavar="NAME", help="check a local application routing profile without executing it")
    preview.add_argument("--services", metavar="LIST", help="preview requires postgres, redis, queue or explicitly none")
    preview.add_argument("--shared", metavar="LIST", help="known shared mutable services (postgres, redis, queue)")
    preview.add_argument("--explain", action="store_true", help="show each candidate in the text report")
    preview.add_argument("--json", action="store_true", help="return a machine-readable report")
    agents.add_commands(commands)
    dashboard = commands.add_parser("status", help="show workspaces, agents, processes, resources and reuse")
    dashboard.add_argument("--json", action="store_true", help="return a machine-readable report")
    dashboard.add_argument("--disk", action="store_true", help="also measure disk allocation per checkout")
    dashboard.add_argument("--port", type=int, help="check for a visible TCP listener on this local port")
    diagnostics = commands.add_parser("doctor", help="check repository, host executables and cleanup prerequisites")
    diagnostics.add_argument("--json", action="store_true", help="include executable paths and the full setup profile")
    claim = commands.add_parser("acquire", help="reserve a checkout on a new task branch")
    claim.add_argument("branch")
    claim.add_argument("--owner", required=True, help="tool:session identifier")
    claim.add_argument("--explain", action="store_true", help="include candidate rankings in the receipt")
    claim.add_argument("--base", help="use a local revision instead of fetching origin HEAD")
    allocation = claim.add_mutually_exclusive_group()
    allocation.add_argument("--task", help="infer setup preferences from a short task description")
    allocation_options(allocation)
    allocation.add_argument("--handoff", action="store_true", help="explicitly lend the current checkout")
    commands.add_parser("check", help="validate a reservation before editing").add_argument("lease")
    adoption = commands.add_parser("adopt", help="verify a legacy Python environment and record its current context")
    adoption.add_argument("part", type=components.component, help="python or python:relative/path")
    adoption.add_argument("lease")
    adoption.add_argument("command", nargs=argparse.REMAINDER, help="trusted verification script or test module")
    deps = commands.add_parser("deps", help="restore a portable npm snapshot or run script-free npm ci")
    deps.add_argument("lease")
    deps.add_argument("--strategy", choices=["auto", "snapshot"], default="auto",
                      help="publish on shared demand (default), or always publish on a miss")
    warm = commands.add_parser("prewarm", help="prepare detached npm workspaces for the next batch")
    warm.add_argument("--base", help="local revision instead of fetching origin HEAD")
    warm.add_argument("--count", type=int, help="target ready slots, up to the pool limit")
    task = commands.add_parser("run", help="run one foreground command in a reserved checkout")
    flags = task.add_mutually_exclusive_group()
    flags.add_argument("--prepare", action="store_true", help="record successful dependency setup")
    flags.add_argument("--prepare-part", type=components.component, metavar="PART",
                       help="record a node or python tree, optionally scoped to :relative/path")
    flags.add_argument("--live", action="store_true", help="reserve one of three local runtime slots")
    flags.add_argument("--reuse-live", action="store_true",
                       help="reuse a matching preview on this lease, or start it in the foreground")
    flags.add_argument("--patch", metavar="FILE", help="check a patch in a scratch copy of a warm npm slot")
    task.add_argument("--level", choices=provisioning.LEVELS[2:], help="enforce component and resource checks")
    task.add_argument("--needs", type=components.needs, help="required keys for guarded tests or previews")
    task.add_argument("--isolated", action="store_true", help="caller verified application routing for named services")
    task.add_argument("--routes", metavar="NAME", help="apply a local routing profile to this guarded launch")
    task.add_argument("--route-check", metavar="FILE", help="trusted executable reporting effective settings as JSON")
    task.add_argument("--services", type=lambda text: () if text == "none" else services.requested(text),
                      metavar="LIST", help="none or comma-separated postgres, redis and optional routed queue")
    task.add_argument("--wait", type=int, metavar="SECONDS", help="queue for a resource-aware live permit")
    task.add_argument("--priority", choices=PRIORITIES, help="queue priority with --wait (default normal)")
    task.add_argument("--orphan-grace", type=int, metavar="SECONDS",
                      help="managed live launches: grace after losing the CLI (default 30)")
    task.add_argument("--release-on-success", action="store_true", help="return a clean lease after a final check")
    task.add_argument("lease")
    task.add_argument("command", nargs=argparse.REMAINDER)
    from artifacts import release_guide

    release_parser = commands.add_parser(
        "release", help="return a clean checkout; preserve the branch",
        description="Return a clean checkout while preserving the task branch.",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=release_guide())
    release_parser.add_argument("lease", metavar="LEASE", help="private handle for this reservation")
    commands.add_parser("stop", help="ask this lease's guardian to stop its live command").add_argument("lease")
    routes = commands.add_parser("routes", help="manage clone-local application variable mappings",
                                 description="Store names only. Apply with --routes NAME --route-check FILE.")
    operations = routes.add_subparsers(dest="operation", required=True)
    for operation in ("set", "show", "remove"):
        route = operations.add_parser(operation)
        route.add_argument("name")
        if operation == "set":
            route.add_argument("settings", metavar="VARIABLE=role", nargs="+",
                               help="port, host, port_file, cache, sqlite, namespace, postgres, redis, "
                                    "prefix, broker, results or queue (example: APP_PORT=port APP_DB=sqlite)")
    service = commands.add_parser("services", help="manage opt-in local Docker pools")
    service.add_argument("operation", choices=("hold", "gc"),
                         help="retain engines until stdin closes or collect stopped users")
    service.add_argument("--idle-seconds", type=int, help="hold only: maximum adaptive idle time per engine")
    gc = commands.add_parser("gc", help="preview or apply idle retention policy")
    cleanup = gc.add_mutually_exclusive_group()
    cleanup.add_argument("--remove", metavar="ID")
    cleanup.add_argument("--apply", action="store_true", help="retire eligible idle slots")
    commands.add_parser("help", help="show command help, e.g. twiggle help release").add_argument(
        "topic", nargs="?", choices=commands.choices, metavar="COMMAND")
    args = parser.parse_args()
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
    if args.action == "ui":
        from dashboard import open_ui

        return open_ui(args.directory, sample, doctor)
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
        from integration import setup

        paths = setup(check=args.check, remove=args.remove, allow=args.permissions)
        for path, installed in paths.items():
            state = "Update" if installed is None else "Ready" if installed else "Absent"
            print(f"{state:<8} {path}")
        if None in paths.values():
            print("Run twiggle setup to update the existing personal rules, then open a fresh chat.")
        if all(paths.values()):
            print("Open a new chat after running twiggle enable in a chosen clone.")
        return int(args.check and not all(paths.values()))
    if args.action == "preflight":
        os.environ["GIT_NO_LAZY_FETCH"] = "1"
        if args.lease is None and args.base is None:
            args.base = "HEAD"
        if args.lease is not None and args.fresh:
            parser.error("--fresh cannot select a different workspace with --lease")
    base = "HEAD" if args.action == "inspect" else getattr(args, "base", None)
    reg = Registry(args.directory, base)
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

        output = work(reg, args, acquire)
    elif args.action == "current":
        from integration import current

        output = current(reg, args.branch, list_all=args.all)
    elif args.action == "recover":
        from integration import recover

        output = recover(reg, args.branch, release)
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
        if args.action == "gc" and args.apply:
            output = collect(reg, plan)
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Refused, OSError, ValueError, KeyError) as error:
        print(f"twiggle: {error}", file=sys.stderr)
        sys.exit(1)
