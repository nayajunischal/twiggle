#!/usr/bin/env python3
"""Twiggle: reusable Git workspaces for parallel coding agents."""

import argparse
import fcntl
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from discovery import (
    Refused,
    changes,
    describe,
    git,
    kind_of,
    profile,
    validate_checkout,
    verify_switch,
    worktrees,
)
from registry import Registry, reserve, write_json
from runtime import discover_live, start_live

POOL_LIMIT = 8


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


def environment(reg, root, clean_base=None):
    summary = clean_base or profile(root, "HEAD")
    cache = reg.home / "profile.json"
    saved = json.loads(cache.read_text()) if cache.exists() else {}
    if saved.get("fingerprint") != summary["fingerprint"]:
        saved = describe(root, summary)
        if clean_base:
            write_json(cache, saved)
    modified = [] if clean_base else [path for path in changes(root) if kind_of(path)]
    return {**saved, "modified_inputs": modified}


def idle(reg, key, slot, removing=False):
    if slot.get("lease") or slot.get("borrowed"):
        raise Refused("reserved or borrowed checkout")
    info = reg.identify(key, slot)
    if not info.get("detached") or info["HEAD"] != slot["head"]:
        raise Refused("idle checkout moved to a different branch or commit")
    path = Path(slot["path"])
    if not git(path, "for-each-ref", "--count=1", "--contains=" + slot["head"],
               "--format=%(refname)", "refs/heads", "refs/remotes"):
        raise Refused("no branch preserves the released commit")
    if reg.busy(key):
        raise Refused("a managed command is still running")
    validate_checkout(path, info, pooled=True, removing=removing, verified_gitdir=slot["gitdir"])
    return path


def inventory(reg, cleanup=False):
    slots = []
    known = set()
    for key, slot in reg.slots.items():
        known.add(slot["path"])
        row = {name: slot.get(name) for name in ("path", "branch", "owner", "updated")}
        row.update(id=key, kind="borrowed" if slot.get("borrowed") else "pool")
        try:
            if slot.get("lease"):
                reg.find_lease(slot["lease"])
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
        slots.append(row)
    for path, info in reg.trees.items():
        if path not in known:
            slots.append({"path": path, "branch": info.get("branch"), "state": "protected",
                          "kind": "primary" if path == str(reg.primary) else "external"})
    return slots


def choose(reg, fingerprint, args, primary, skipped):
    if args.handoff:
        path = str(reg.root)
        if any(slot["path"] == path for slot in reg.slots.values()):
            raise Refused("checkout already registered; use its lease")
        return secrets.token_hex(8), {"path": path, "borrowed": True}, "handoff"

    # A source-only task should leave matching prepared slots for other agents.
    candidates = sorted(reg.slots.items(), key=lambda item: (
        not item[1].get("prepared") if args.cold else item[1].get("prepared") == fingerprint,
        item[1]["updated"]), reverse=True)
    for key, slot in candidates:
        if key not in skipped and not (slot.get("lease") or slot.get("pending") or slot.get("borrowed")):
            return key, slot, "reused"
    if sum(not slot.get("borrowed") for slot in reg.slots.values()) >= POOL_LIMIT:
        raise Refused("pool full; inspect reservations and review blocked slots")
    key = secrets.token_hex(8)
    repo_id = hashlib.sha256(os.fsencode(reg.home)).hexdigest()[:12]
    parent = primary.parent / f".{reg.home.name}-{repo_id}"
    parent.mkdir(mode=0o700, exist_ok=True)
    path = parent / key
    if parent.is_symlink() or os.path.lexists(path):
        raise Refused("pool location is occupied or linked")
    return key, {"path": str(path)}, "created"


def acquire(reg, args):
    branch = args.branch
    if git(reg.root, "check-ref-format", "--branch", branch) != branch:
        raise Refused("use a literal new branch name")
    if git(reg.root, "branch", "--list", branch):
        raise Refused("branch already exists; choose a fresh task branch")
    base = resolve(reg.root, args.base) if args.base else default_base(reg)
    summary = profile(reg.root, base)
    fingerprint = summary["fingerprint"]
    primary = Path(next(iter(worktrees(reg.root))))
    skipped = set()
    token = secrets.token_hex(16)
    while True:
        with reg.locked():
            if any(s.get("lease") and s["branch"] == branch for s in reg.slots.values()):
                raise Refused("task branch is already reserved")
            key, candidate, action = choose(reg, fingerprint, args, primary, skipped)
            previous = reg.slots.get(key)
            slot = dict(candidate, branch=branch, owner=args.owner, lease=token,
                        updated=int(time.time()), base=base)
            pending = reg.begin(key, slot, "acquire")
        path = Path(slot["path"])
        try:
            before = None
            if action == "reused":
                idle(reg, key, previous)
                before = reg.trees[str(path)]
            elif action == "handoff":
                before = reg.trees.get(str(path))
                validate_checkout(path, before, pooled=False)
                slot.update(original_branch=before.get("branch"), original_head=before["HEAD"])
                # Persist restoration details before touching a borrowed checkout.
                updated = dict(slot, pending="acquire")
                reg.finish(key, pending, updated)
                pending = updated
            break
        except (Refused, OSError):
            reg.finish(key, pending, previous)
            if action != "reused":
                raise
            skipped.add(key)

    with reg.switching(key, pending, previous, before):
        if action == "created":
            git(reg.root, "worktree", "add", "--no-track", "-b", branch, str(path), base)
            gitdir = Path(git(path, "rev-parse", "--absolute-git-dir"))
            (gitdir / f"{reg.home.name}-id").write_text(key)
            slot["gitdir"] = str(gitdir)
        else:
            git(path, "switch", "--no-overwrite-ignore", "--no-track", "-c", branch, base)
            if action == "handoff":
                slot["gitdir"] = git(path, "rev-parse", "--absolute-git-dir")
        verify_switch(path, base, branch)
    reg.refresh_trees()
    reg.confirm_branch(key, slot)
    env = environment(reg, path, clean_base=summary)
    if slot.get("prepared") != fingerprint:
        slot.pop("prepared", None)
    reg.finish(key, pending, slot)
    return {"action": action, "id": key, "path": str(path), "lease": token,
            "branch": branch, "base": base, "profile": env,
            "preparation_matches": slot.get("prepared") == fingerprint}


def check(reg, token):
    key, slot = reg.find_lease(token)
    env = environment(reg, Path(slot["path"]))
    running = reg.busy(key)
    return {"id": key, "path": slot["path"], "branch": slot["branch"], "profile": env,
            "preparation_matches": not env["modified_inputs"] and
            slot.get("prepared") == env["fingerprint"], "running": running,
            "live": discover_live(reg, key, slot) if running else None}


def release(reg, token):
    with reg.locked():
        key, slot = reg.lookup(token)
        if reg.busy(key):
            raise Refused("a managed command is still running")
        pending = reg.begin(key, slot, "release")
    path = Path(slot["path"])
    borrowed = slot.get("borrowed")
    original = slot.get("original_branch")
    try:
        info = reg.confirm_branch(key, slot)
        validate_checkout(path, info, pooled=not borrowed, verified_gitdir=slot["gitdir"])
        if original and resolve(path, original) != slot["original_head"]:
            raise Refused("original branch moved; inspect before restoring")
    except (Refused, OSError):
        reg.finish(key, pending, slot)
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
    if not borrowed:
        slot.update(lease=None, owner=None, updated=int(time.time()), head=info["HEAD"])
    reg.finish(key, pending, None if borrowed else slot)
    return {"action": "restored" if borrowed else "released", "id": key,
            "branch": slot["branch"], "commit": info["HEAD"]}


def run(reg, args):
    if not args.command:
        raise Refused("supply a command after --")
    with ExitStack() as stack:
        env = os.environ.copy()
        descriptors = []
        with reg.locked(read_only=not args.prepare):
            key, slot = reg.find_lease(args.lease)
            path = Path(slot["path"])
            running = reserve(reg.command_lock(key))
            if not running:
                raise Refused("another command is running in this workspace")
            descriptors.append(stack.enter_context(running).fileno())
            if args.live:
                descriptors.append(start_live(reg, stack, key, path, env))
            if args.prepare:
                before = environment(reg, path)
                if before["modified_inputs"] or not before["inputs"]:
                    raise Refused("preparation requires committed, recognized setup inputs")
                reg.begin_setup(slot)
        # Keep only the workspace and optional live permit locked while the child runs.
        if args.patch:
            from verification import patched_checkout

            path = stack.enter_context(patched_checkout(slot, reg.trees[str(path)], args.patch))
        env["PWD"] = str(path)
        result = subprocess.run(args.command, cwd=path, env=env, pass_fds=descriptors, check=False)
        if args.prepare and result.returncode == 0:
            with reg.locked():
                _, slot = reg.find_lease(args.lease)
                after = environment(reg, path)
                if after["fingerprint"] != before["fingerprint"] or after["modified_inputs"]:
                    raise Refused("setup inputs changed during preparation; not recorded")
                slot["prepared"] = after["fingerprint"]
                reg.save()
        return result.returncode


def remove(reg, key):
    if key not in reg.slots:
        raise Refused("unknown pool ID")
    path = idle(reg, key, reg.slots[key], removing=True)
    if Path.cwd().is_relative_to(path) or reg.root == path:
        raise Refused("run cleanup from outside the selected workspace")
    if not shutil.which("lsof"):
        raise Refused("cannot check for open files: install lsof")
    probe = subprocess.run(["lsof", "-nP", "-t", "+D", str(path)], capture_output=True, check=False)
    if probe.returncode != 1 or probe.stdout or probe.stderr:
        raise Refused("open files or uncertain process ownership; skipping removal")
    git(reg.root, "worktree", "remove", str(path))
    del reg.slots[key]
    reg.save()
    reg.command_lock(key).unlink(missing_ok=True)
    return {"action": "removed", "id": key, "path": str(path)}


def main():
    parser = argparse.ArgumentParser(prog="twiggle", description=__doc__)
    parser.add_argument("-C", dest="directory", default=".", help="target Git checkout")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("demo", help="try two tasks in a disposable offline repository")
    commands.add_parser("inspect", help="read-only inventory and environment discovery")
    claim = commands.add_parser("acquire", help="reserve a checkout on a new task branch")
    claim.add_argument("branch")
    claim.add_argument("--owner", required=True, help="tool:session identifier")
    claim.add_argument("--base", help="use a local revision instead of fetching origin HEAD")
    claim.add_argument("--cold", action="store_true", help="prefer unprepared slots for source-only work")
    claim.add_argument("--handoff", action="store_true", help="explicitly lend the current checkout")
    commands.add_parser("check", help="validate a reservation before editing").add_argument("lease")
    deps = commands.add_parser("deps", help="restore a portable npm snapshot or run script-free npm ci")
    deps.add_argument("lease")
    task = commands.add_parser("run", help="run one foreground command in a reserved checkout")
    flags = task.add_mutually_exclusive_group()
    flags.add_argument("--prepare", action="store_true", help="record successful dependency setup")
    flags.add_argument("--live", action="store_true", help="reserve one of three local runtime slots")
    flags.add_argument("--patch", metavar="FILE", help="check a patch in a scratch copy of a warm npm slot")
    task.add_argument("lease")
    task.add_argument("command", nargs=argparse.REMAINDER)
    commands.add_parser("release", help="return a clean checkout; preserve the branch").add_argument("lease")
    gc = commands.add_parser("gc", help="preview cleanup, or retire one empty managed checkout")
    gc.add_argument("--remove", metavar="ID")
    args = parser.parse_args()
    if args.action == "demo":
        from demo import demonstrate

        demonstrate(Path(__file__).resolve())
        return 0
    reg = Registry(args.directory)
    if args.action == "run":
        return run(reg, args)
    if args.action == "deps":
        from npm_deps import prepare

        print(json.dumps(prepare(reg, args.lease), indent=2))
        return 0
    if args.action in ("acquire", "release"):
        output = acquire(reg, args) if args.action == "acquire" else release(reg, args.lease)
        print(json.dumps(output, indent=2))
        return 0
    preview = args.action == "gc" and not args.remove
    with reg.locked(read_only=args.action in ("inspect", "check") or preview):
        if args.action == "inspect":
            output = {"worktrees": inventory(reg), "profile": environment(reg, reg.root)}
        elif args.action == "check":
            output = check(reg, args.lease)
        elif preview:
            output = {"dry_run": True, "worktrees": inventory(reg, cleanup=True)}
        else:
            output = remove(reg, args.remove)
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Refused, OSError, ValueError, KeyError) as error:
        print(f"twiggle: {error}", file=sys.stderr)
        sys.exit(1)
