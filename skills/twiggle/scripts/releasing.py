"""A workspace's way back to the pool: release, retirement and removal.

Release keeps the order that protects a task's work: check the checkout,
preserve what may be kept (approved sensitive files, build outputs),
switch back, and only then free the slot. A failure after something was
preserved raises outcome.Partial, naming it first.

An acquire, prewarm or release that stops halfway is undone here, by the
process that started it or later by `twiggle recover`. Undoing deletes only
what Git wrote from a commit; anything else stays where it is."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import agents
import processes
from discovery import (
    OPERATIONS,
    Refused,
    git,
    git_bytes,
    git_retried,
    keep,
    uninterrupted,
    validate_checkout,
    verify_switch,
    worktrees,
)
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
        raise Refused("a managed command is still running", code="workspace_busy", then=("twiggle", "status"))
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
        raise Refused(f"{error}\nRelease troubleshooting: twiggle release --help", like=error) from error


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
    except (Refused, OSError, KeyboardInterrupt) as error:
        try:
            with uninterrupted():
                reg.finish(key, pending, slot)
        except (Refused, OSError) as rollback:
            # Keep the first failure and everything already preserved: a
            # failed rollback must never be the only thing reported.
            stopped(error, kept, f"{STILL_PENDING} Then {reg.recovery_hint(key, slot)}.", retryable=False,
                    ask_user=reg.recovery(key, slot),
                    second=f"Twiggle could not clear the release in progress ({reason(rollback)})")
        if preserved(kept):
            stopped(error, kept, "Check twiggle sensitive list before retrying.")
        raise
    try:
        switch_back(reg, key, pending, slot, info)
        return finish_release(reg, key, pending, slot, info, kept)
    except (Refused, OSError, KeyboardInterrupt) as error:
        if in_transition(reg, key, pending):
            stopped(error, kept, f"{INSPECT_FIRST} Then {reg.recovery_hint(key, slot)}.", retryable=False,
                    ask_user=reg.recovery(key, slot))
        if preserved(kept):
            stopped(error, kept, "Retry twiggle release LEASE once the cause is fixed.")
        raise


def stopped(error, kept, remedy, **details):
    """Report a release cut short by a failure or by Ctrl-C."""
    if isinstance(error, KeyboardInterrupt):
        raise KeyboardInterrupt(str(Partial("the release did not finish", preserved(kept), remedy, **details))) from error
    raise Partial(error, preserved(kept), remedy, **details) from error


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
            raise Refused("agent attached; close the host first, then use pause --closed if needed",
                          code="agent_attached", then=("twiggle", "status"))
        if reg.busy(key):
            raise Refused("a managed command is still running", code="workspace_busy", then=("twiggle", "status"))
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
    if outputs or sensitive_files:
        validate_checkout(path, info, pooled=True, verified_gitdir=slot["gitdir"], explain_ignored=True)
    return info


def switch_back(reg, key, pending, slot, info):
    """Return the checkout to its original branch or commit."""
    path = Path(slot["path"])
    original = slot.get("original_branch")
    with reg.switching(key, pending, slot, info, undo=None if original else lambda: reattach(reg, slot)):
        if original:
            keep(path, info["HEAD"])  # First: switching a borrowed checkout can't be undone.
            git(path, "switch", "--quiet", "--no-overwrite-ignore", "--no-guess",
                original.removeprefix("refs/heads/"))
        else:
            git(path, "switch", "--quiet", "--no-overwrite-ignore", "--detach",
                slot.get("original_head", info["HEAD"]))
        verify_switch(path, slot.get("original_head", info["HEAD"]),
                      original.removeprefix("refs/heads/") if original else None)
        if not original:
            keep(path, info["HEAD"])  # Last: a release that is undone leaves no ref behind.


def reattach(reg, slot):
    """Undo the switch of an unfinished release. Only HEAD moved, from the task
    branch to its commit, so point it back and leave every file alone."""
    path, ref = slot["path"], "refs/heads/" + slot["branch"]
    trees = worktrees(reg.root)
    info = trees.get(path)
    if info and info.get("branch") == ref:
        return True
    if (not info or not info.get("detached") or any(tree.get("branch") == ref for tree in trees.values())
            or resolve(reg.root, ref) != info["HEAD"]):
        return False
    git(path, "symbolic-ref", "-m", "twiggle: undo release", "HEAD", ref)
    return True


# The hook that made a switch fail must not make undoing it fail too.
NO_HOOKS = ("-c", "core.hooksPath=/dev/null")


def undo(reg, key, pending, previous):
    """Put back what an unfinished acquire or prewarm changed. True once the
    folder and branch are as they were; False if that can't be done without
    touching something Git didn't write from a commit."""
    path, base = Path(pending["path"]), pending["base"]
    ref = "refs/heads/" + pending["branch"] if pending.get("branch") else None
    info = worktrees(reg.root).get(str(path))
    if pending.get("borrowed") or (info and info.get("branch") not in (None, ref)):
        return False
    if not (restore_slot(reg, key, previous, info, base) if previous else discard(reg, key, path, info, base)):
        return False
    if ref:
        drop_unused(reg, ref, base)
    return True


def restore_slot(reg, key, previous, info, base):
    """Return a reused slot to the commit it was released at. It was clean and
    idle when the switch began."""
    path, head = Path(previous["path"]), previous["head"]
    if not info or info["HEAD"] not in (head, base):
        return False
    reg.refresh_trees()
    reg.identify(key, previous)
    if any((Path(previous["gitdir"]) / name).exists() for name in OPERATIONS):
        return False
    unmoved = info.get("detached") and info["HEAD"] == head
    if unmoved and base != head:
        # Git moves HEAD last, so the files may be a mix of both commits.
        found = mismatches(path, head)
        if not from_checkout(path, base, found):
            return False
        for name in (name for name, state in found.items() if state == "?"):
            (path / name).unlink()
            for folder in list(Path(name).parents)[:-1]:
                if any((path / folder).iterdir()):
                    break
                (path / folder).rmdir()
        git(path, *NO_HOOKS, "switch", "--quiet", "--discard-changes", "--detach", head)
    elif not unmoved:
        validate_checkout(path, info, pooled=True)
        git(path, *NO_HOOKS, "switch", "--quiet", "--no-overwrite-ignore", "--detach", head)
    verify_switch(path, head)
    return True


def discard(reg, key, path, info, base):
    """Remove a worktree this transition created, unless it holds anything else."""
    if path != reg.pool_folder() / key or path.is_symlink():
        return False
    if os.path.lexists(path):
        if not info or not os.path.lexists(path / ".git"):
            path.rmdir()  # Git stopped before it wrote anything here. Fails unless empty.
        elif not only_from_git(reg, key, path, info, base):
            return False
    if info:
        # A half-made worktree can still carry Git's own lock, hence twice.
        git_retried(reg.root, "worktree", "remove", "--force", "--force", str(path))
    return not os.path.lexists(path)


def only_from_git(reg, key, path, info, base):
    """True if Git wrote every file here from `base`.

    Nobody was given this path, so other files come from a checkout hook. Git
    saves the index before it runs one: without an index the checkout was cut
    short, no hook ran, and missing or half-written files are Git's own."""
    gitdir = Path(git(path, "rev-parse", "--absolute-git-dir"))
    if os.listdir(path) == [".git"] and not info["HEAD"].strip("0"):
        return True  # Git was still registering this folder.
    cut_short = not (gitdir / "index").exists()
    if (info["HEAD"] != base or gitdir != reg.home.parent / "worktrees" / key
            or any((gitdir / name).exists() for name in OPERATIONS)):
        return False
    found = mismatches(path, base, "--ignored=matching")
    # Line-ending rules can make files differ as soon as Git has written them.
    return from_checkout(path, base, found) if cut_short else all(
        state == "M" and half_written(path, base, name, whole=True) for name, state in found.items())


def mismatches(path, commit, *flags):
    """{file: "M", "D", "?" and so on} for everything in path that differs from
    `commit`. Uses a private index, because the checkout's own may be missing or
    half updated."""
    with tempfile.TemporaryDirectory(prefix="twiggle-undo-") as folder:
        index = os.path.join(folder, "index")
        git(path, "read-tree", commit, index=index)
        rows = git(path, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all",
                   "--ignore-submodules=none", *flags, index=index).split("\0")
    # The first column compares that index with HEAD, which says nothing about the files.
    return {row[3:]: row[1] for row in rows if row and row[1] != " "}


def from_checkout(path, base, found):
    """True if an unfinished checkout of `base` explains every file in `found`:
    it is missing, matches `base`, or is the start of what Git was writing."""
    ours = mismatches(path, base, "--ignored=matching") if found else {}
    return all(state == "D" or name not in ours or ours[name] == "M" and half_written(path, base, name)
               for name, state in found.items())


def half_written(path, base, name, whole=False):
    file = path / name
    if not file.is_file() or file.is_symlink():
        return False
    data, written = file.read_bytes(), git_bytes(path, "cat-file", "--filters", f"{base}:{name}")
    return data == written if whole else written.startswith(data)


def drop_unused(reg, ref, base):
    """Delete a new task branch that never got a commit, so its name can be used
    again. `acquire` checked that no branch had this name when it started."""
    if any(tree.get("branch") == ref for tree in worktrees(reg.root).values()):
        return
    try:
        git(reg.root, "update-ref", "-d", ref, base)  # Only while it still points at base.
    except Refused:
        pass  # Never created, or it has moved and is no longer ours.


def recover_interrupted(reg, key, slot):
    """Clear a transition whose process is gone, or a reservation whose folder
    is. The caller has a person's confirmation. Returns what became of it:

    - "reserved": an unfinished release; the reservation is back;
    - "available": the slot is back in the pool;
    - "removed": the folder is gone and so is its record;
    - "kept": files Twiggle can't account for. They stay in place as an
      ordinary Git worktree, which Twiggle no longer manages."""
    path, operation = Path(slot["path"]), slot.get("pending")
    with reg.locked():
        if reg.slots.get(key) != slot:
            raise Refused("workspace changed during recovery; check twiggle status")
        reg.take_turn(key)
    # Git, or a hook it started, can outlive the Twiggle process that was killed.
    # A borrowed checkout is the user's own, with their shell and editor in it.
    # Recovery changes no file there, so nothing needs to be closed first.
    if operation and not slot.get("borrowed") and path.is_dir() and open_files(path):
        reg.end_turn(key)
        raise Refused("a process still uses this workspace, or open files could not be checked; "
                      "close it, then try again", code="workspace_busy")
    if operation and not slot.get("borrowed"):
        # Nothing is running here, so a lock Git left behind can only be stale.
        (reg.home.parent / "worktrees" / key / "index.lock").unlink(missing_ok=True)
    # Entries saved by an older version don't carry `previous`. For a release
    # or removal it is the entry itself; otherwise nothing proves what was there.
    previous = slot.get("previous", {k: v for k, v in slot.items() if k not in ("pending", "displaced")})
    state, replacement = None, None
    try:
        if operation == "release" and not slot.get("borrowed") and reattach(reg, slot):
            state, replacement = "reserved", previous
        elif operation == "remove" and path.is_dir() and untouched(reg, key, previous):
            state, replacement = "available", previous
        elif operation in ("acquire", "prewarm") and "previous" in slot and undo(reg, key, slot, previous):
            state, replacement = "available" if previous else "removed", previous
    except (Refused, OSError):
        pass  # Not provable: leave the files to a person.
    reg.finish(key, slot, replacement)
    return state or ("kept" if os.path.lexists(path) else "removed")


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
        except KeyboardInterrupt:
            result["cleanup"] = {"skipped": "interrupted"}  # The release itself is done: say so.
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


def open_files(path):
    """True if a process uses anything below path, or if that can't be told."""
    if processes.proc_available():
        found = processes.proc_uses(path)
        if found is not None:
            return found
    if not shutil.which("lsof"):
        raise Refused("cannot check for open files: install lsof")
    probe = subprocess.run(["lsof", "-nP", "-t", "+D", str(path)], capture_output=True, check=False)
    others = set(probe.stdout.split()) - {str(os.getpid()).encode()}  # Twiggle's own locks are open files too.
    return bool(others or probe.stderr or (probe.returncode != 1 and not probe.stdout))


def remove(reg, key, automatic=False):
    with reg.locked():
        if key not in reg.slots:
            raise Refused("unknown pool ID")
        slot = reg.slots[key]
        if slot.get("pending"):
            raise reg.unfinished(key, slot)
        if slot.get("lease") or slot.get("borrowed"):
            raise Refused("reserved or borrowed checkout")
        if automatic and key not in retirement(reg.slots, pressure(reg.root), pool_limit(reg.root)):
            raise Refused("retention changed")
        pending = reg.begin(key, slot, "remove")
    try:
        path = idle(reg, key, slot, removing=True)
        if Path.cwd().is_relative_to(path) or reg.root == path:
            raise Refused("run cleanup from outside the selected workspace")
        if open_files(path):
            raise Refused("open files or uncertain process ownership; skipping removal")
        # Large folders can take lsof a while. Recheck the checkout and dependency stamp after the walk.
        reg.refresh_trees()
        idle(reg, key, slot, removing=True)
        clones = submodule_clones(Path(slot["gitdir"]))
        check_submodules(path, clones)
    except (Refused, OSError, KeyboardInterrupt):
        with uninterrupted():
            reg.finish(key, pending, slot)
        raise
    with reg.switching(key, pending, slot, reg.trees[str(path)], undo=lambda: untouched(reg, key, slot)):
        # Git removes a worktree with submodules only by force. Everything it would refuse was checked above.
        git_retried(reg.root, "worktree", "remove", *(["--force"] if clones else []), str(path))
    reg.finish(key, pending, None)
    reg.command_lock(key).unlink(missing_ok=True)
    reg.host_lock(key).unlink(missing_ok=True)
    return {"action": "removed", "id": key, "path": str(path)}


def submodule_clones(gitdir):
    """Every submodule repository Git keeps for one worktree, nested ones too.
    They are deleted along with it."""
    found = []
    for folder, names, files in os.walk(gitdir / "modules"):
        if "HEAD" in files and "objects" in names:
            found.append(Path(folder))
            names[:] = [name for name in names if name == "modules"]
    return found


def check_submodules(path, clones):
    """Refuse to delete a submodule's only copy of a commit, a stash or an ignored file.
    The status of the outer checkout, checked before, covers edits but none of these."""
    for clone in clones:
        name = str(clone).partition("/modules/")[2]
        lost = git(clone, "--git-dir=.", "rev-list", "--max-count=1", "--abbrev-commit", "--reflog", "--branches",
                   "--glob=refs/stash", "HEAD", "--not", "--remotes", "--")
        if lost:
            raise Refused(f"submodule {name!a} has work that is not on its remote ({lost}); push it before removing "
                          "this workspace", code="unpushed_submodule")
        # Empty after `git submodule deinit`, which also deletes the checkout.
        folder = git(clone, "--git-dir=.", "config", "--default", "", "--get", "core.worktree")
        if not folder:
            continue
        tree = (clone / folder).resolve()
        if not tree.is_relative_to(path):
            raise Refused(f"submodule {name!a} is checked out outside this workspace")
        if os.path.lexists(tree / ".git"):
            ignored = [row[3:] for row in git(tree, "status", "--porcelain=v1", "-z", "--ignored=matching",
                                              "--untracked-files=normal").split("\0") if row]
            if ignored:
                raise Refused(f"submodule {name!a} has files that need review before removal: {ignored[0]!a}",
                              code="ignored_files", then=("git", "-C", str(tree), "status", "--short", "--ignored"))


def untouched(reg, key, slot):
    """True if an unfinished removal hadn't deleted anything yet."""
    reg.refresh_trees()
    idle(reg, key, slot)
    return True


def collect(reg, plan, limit=None):
    removed, skipped = [], []
    for key, reason in list(plan.items())[:limit]:
        try:
            removed.append({**remove(reg, key, automatic=True), "reason": reason})
        except (Refused, OSError) as error:
            skipped.append({"id": key, "reason": str(error)})
    return {"dry_run": False, "removed": removed, "skipped": skipped}
