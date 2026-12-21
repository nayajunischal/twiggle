"""A workspace's way back to the pool: release, retirement and removal.

Release keeps the order that protects a task's work: check the checkout,
preserve what may be kept (approved sensitive files, build outputs),
switch back, and only then free the slot. A failure after something was
preserved raises outcome.Partial, naming it first."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import agents
import processes
from discovery import Refused, git, validate_checkout, verify_switch
from outcome import Partial
from policy import pool_limit, pressure, retirement


def resolve(root, ref):
    return git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")


def idle(reg, key, slot, removing=False):
    if slot.get("lease") or slot.get("borrowed"):
        raise Refused("reserved or borrowed checkout")
    info = reg.identify(key, slot, check_idle=True)
    path = Path(slot["path"])
    if reg.busy(key) or reg.host_busy(key):
        raise Refused("a managed command is still running")
    managed = False
    if removing and slot.get("npm_stamp") and os.path.lexists(path / "node_modules"):
        # Nothing to verify once the user has deleted the directory themselves.
        from snapshots import directory_stamp

        modules = path / "node_modules"
        if (modules.is_symlink() or not modules.is_dir() or modules.stat().st_ino != slot["npm_inode"]
                or directory_stamp(modules) != slot["npm_stamp"]):
            raise Refused("managed dependencies changed; inspect before removal")
        managed = True
    validate_checkout(path, info, pooled=True, removing=removing, verified_gitdir=slot["gitdir"],
                      managed_npm=managed)
    return path


def release(reg, token):
    try:
        return _release(reg, token)
    except Partial as error:
        raise Partial(error, None, "Release troubleshooting: twiggle release --help") from error
    except Refused as error:
        raise Refused(f"{error}\nRelease troubleshooting: twiggle release --help") from error


INSPECT_FIRST = ("Do not retry release yet: Git may already have switched this checkout, so Twiggle keeps "
                 "the workspace marked as in transition. Inspect the checkout (git status in it, and "
                 "twiggle status) before changing anything.")


STILL_PENDING = ("Do not retry release yet: Twiggle could not clear the release in progress, so the "
                 "workspace stays marked as in transition and a retry is refused. Git has not switched "
                 "this checkout. Check twiggle sensitive list, then inspect the checkout (git status in "
                 "it, and twiggle status) before changing anything.")


def reason(error):
    return getattr(error, "strerror", None) or str(error)


def _release(reg, token):
    key, slot, pending = begin_release(reg, token)
    kept = {"backups": [], "archived": None}
    try:
        info = check_and_preserve(reg, key, slot, kept)
    except (Refused, OSError) as error:
        try:
            reg.finish(key, pending, slot)
        except (Refused, OSError) as rollback:
            # Keep the first failure and everything already preserved: a
            # failed rollback must never be the only thing reported.
            raise Partial(error, preserved(kept), STILL_PENDING, retryable=False,
                          then=f"Twiggle could not clear the release in progress ({reason(rollback)})") from error
        if preserved(kept):
            raise Partial(error, preserved(kept), "Check twiggle sensitive list before retrying.") from error
        raise
    try:
        switch_back(reg, key, pending, slot, info)
        return finish_release(reg, key, pending, slot, info, kept)
    except (Refused, OSError) as error:
        if in_transition(reg, key, pending):
            raise Partial(error, preserved(kept), INSPECT_FIRST, retryable=False) from error
        if preserved(kept):
            raise Partial(error, preserved(kept), "Retry twiggle release LEASE once the cause is fixed.") from error
        raise


def preserved(kept):
    """What this release already kept, for an error that must say it first."""
    parts = []
    if kept["backups"]:
        parts.append(f"approved sensitive files moved to private backups ({', '.join(kept['backups'])})")
    if kept["archived"]:
        parts.append(f"ignored build outputs archived at {str(kept['archived'])!a}"
                     + (f" (it {kept['archive_warning']})" if kept.get("archive_warning") else ""))
    return "; ".join(parts) or None


def in_transition(reg, key, pending):
    """True if the saved registry still marks this release as in progress (Git
    may have moved), so a retry would be refused. Unknown counts as true."""
    try:
        with reg.locked(read_only=True):
            return reg.slots.get(key) == pending
    except (OSError, Refused, ValueError):
        return True


def begin_release(reg, token):
    """Claim the slot for release if nothing is attached or running in it."""
    with reg.locked():
        key, slot = reg.lookup(token)
        if reg.host_busy(key) or slot.get("agent", {}).get("state", "paused") != "paused":
            raise Refused("agent attached; close the host first, then use pause --closed if needed")
        if reg.busy(key):
            raise Refused("a managed command is still running")
        return key, slot, reg.begin(key, slot, "release")


def check_and_preserve(reg, key, slot, kept):
    """Check the checkout, then move approved sensitive files and archive
    build outputs, recording each in `kept` as soon as it is done. Returns the
    checkout's confirmed state."""
    path = Path(slot["path"])
    original = slot.get("original_branch")
    outputs, sensitive_files = [], []
    with processes.guard_switch(reg, path):
        info = reg.confirm_branch(key, slot)
        validate_checkout(path, info, pooled=not slot.get("borrowed"), verified_gitdir=slot["gitdir"],
                          explain_ignored=True, outputs=outputs, sensitive_files=sensitive_files)
    if original and resolve(path, original) != slot["original_head"]:
        raise Refused("original branch moved; inspect before restoring")
    if sensitive_files or outputs:
        from sensitive import preserve

        kept["backups"], protected = preserve(reg, path, sensitive_files, info["HEAD"],
                                              origin={"branch": slot["branch"], "workspace": key}, outputs=outputs)
    if kept["backups"]:
        # Automatic releases return no receipt: this line is the caller's own record.
        print(f"twiggle: private backups saved for branch {slot['branch']!a}: {', '.join(kept['backups'])}; "
              "see twiggle sensitive list", file=sys.stderr)
    if outputs:
        from artifacts import archive

        kept["archived"], kept["archive_warning"] = archive(reg.home, path, outputs, info["HEAD"], protected)
        # Also visible for implicit releases and a subsequent failed Git switch.
        print(f"twiggle: preserved ignored outputs at {str(kept['archived'])!a}", file=sys.stderr)
        if kept["archive_warning"]:
            print(f"twiggle: warning: the output archive {kept['archive_warning']}", file=sys.stderr)
    if outputs or kept["backups"]:
        validate_checkout(path, info, pooled=True, verified_gitdir=slot["gitdir"], explain_ignored=True)
    return info


def switch_back(reg, key, pending, slot, info):
    """Return the checkout to its original branch or commit."""
    path = Path(slot["path"])
    original = slot.get("original_branch")
    with reg.switching(key, pending, slot, info):
        if original:
            git(path, "switch", "--no-overwrite-ignore", "--no-guess",
                original.removeprefix("refs/heads/"))
        else:
            git(path, "switch", "--no-overwrite-ignore", "--detach",
                slot.get("original_head", info["HEAD"]))
        verify_switch(path, slot.get("original_head", info["HEAD"]),
                      original.removeprefix("refs/heads/") if original else None)


def finish_release(reg, key, pending, slot, info, kept):
    """Free the slot and build the receipt. The release is done before any
    optional maintenance here, which can only add warnings."""
    borrowed = slot.get("borrowed")
    agent = slot.pop("agent", None)
    if not borrowed:
        slot.update(lease=None, owner=None, updated=int(time.time()), head=info["HEAD"])
        for name in ("source", "chat", "needs", "npm_used"):
            slot.pop(name, None)
    reg.finish(key, pending, None if borrowed else slot, counts={"released": 1})
    result = {"action": "restored" if borrowed else "released", "id": key,
              "branch": slot["branch"], "commit": info["HEAD"]}
    if kept["archived"]:
        result["output_archive"] = str(kept["archived"])
    if kept.get("archive_warning"):
        result["output_archive_warning"] = kept["archive_warning"]
    if kept["backups"]:
        result["sensitive_backups"] = kept["backups"]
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


def automatic_release(reg, token, outcome):
    """Release after success; a failure must not read as a failed command."""
    try:
        release(reg, token)
    except (Refused, OSError) as error:
        retryable = getattr(error, "retryable", True)
        advice = ("Do not run it again: fix the cause, then retry only `twiggle release LEASE`." if retryable
                  else "Do not run it again.")
        raise Partial(error, f"{outcome}; the workspace stays reserved", advice,
                      retryable=retryable) from error


def agent_release(reg, token):
    automatic_release(reg, token, "the agent session ended successfully")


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
