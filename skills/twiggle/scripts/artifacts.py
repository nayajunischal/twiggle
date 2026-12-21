"""Set whole ignored output trees aside without trusting them in the next task."""

import os
import stat
import subprocess
import tempfile
from pathlib import Path

import safepath
from discovery import SAFE_GIT, Refused, git_program, sensitive_name

DEFAULTS = {"build", ".build", "dist", "target", "out", "coverage"}


def release_guide():
    names = ", ".join(sorted(DEFAULTS))
    return f"""If release is blocked
  In the original chat, run twiggle current and twiggle check LEASE.
  Keep the handle private. If ownership is uncertain, stop. Don't
  allocate a replacement. Use twiggle status to check active work.

Ignored files need review
  In the verified task worktree, inspect names and the ignore rule:
    git status --short --ignored=matching
    git check-ignore -v -- 'app/generated/'

  Twiggle archives whole ignored directories named:
    {names}
  For a different directory, confirm it contains only generated output.
  With approval, register its exact repo-relative path once per clone.
  Replace app/generated below. No glob or trailing slash:
    git config --local --add twiggle.outputDirectory 'app/generated'
    git config --local --get-all twiggle.outputDirectory
  To undo that rule:
    git config --local --fixed-value --unset-all twiggle.outputDirectory 'app/generated'

  If Git lists individual files instead of the whole ignored directory,
  the setting won't help. Links, nested .git entries and special files
  also block archiving. Keep unknown data and secrets for owner review.
  Never run git clean or broaden ignore rules just to release.

Ignored sensitive files
  Release suggests common credential names together. Check the paths
  before approving private plaintext backups. From the primary checkout:
    twiggle sensitive show
  Any individually ignored regular file can be approved by exact path:
    twiggle sensitive add -- .env api/client_secret.json company-auth.dat
  Future releases remember these paths in this clone. The set command
  replaces all approvals. Never approve a directory, cache or link.
  Retry release in the owning chat. Check twiggle sensitive list for
  backup IDs and sizes. Never print values or put secrets in build rules.

Other blockers
  Changes: keep drafts reserved. Commit only with permission.
  Busy: wait for the task or close its own preview when no longer needed.
  Attached host: let its coordinator release after the host exits.

Retry from the primary checkout
  Once saved, clean and idle, retry twiggle release LEASE as the owner.
  On success, output_archive identifies any preserved files. Archives
  consume disk until reviewed and removed manually; gc leaves them alone."""


def output_directory(root, relative):
    if relative.name not in DEFAULTS:
        result = subprocess.run([git_program(), *SAFE_GIT, "-C", str(root), "config", "--local", "-z",
                                 "--get-all", "twiggle.outputDirectory"], capture_output=True, check=False)
        if result.returncode != 0 or os.fsencode(relative) not in result.stdout.split(b"\0"):
            return False
    directory = root / relative
    if relative.is_absolute() or ".." in relative.parts or directory.is_symlink() or directory.resolve() != directory:
        return False
    return unsafe_contents(directory, root.stat().st_dev) is None


def unsafe_contents(directory, device):
    """Why a tree can't be treated as plain generated output, or None.
    Rejects nested repositories, mounts, links and special files. Doesn't read contents."""
    pending = [directory]
    while pending:
        current = pending.pop()
        info = current.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_dev != device:
            return "a link, mount or special file"
        with os.scandir(current) as entries:
            for entry in entries:
                name = entry.name.casefold()
                if name == ".git" or sensitive_name(name):
                    return "a nested repository or sensitive file"
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    pending.append(Path(entry.path))
                elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    return "a link, mount or special file"
    return None


def check_protected(root, protected):
    """Check approved custom paths before preservation and again in the moved archive."""
    for relative in protected:
        try:
            with safepath.parent(root, relative, what="output directory parent") as (directory, name):
                safepath.lstat_at(directory, name)
        except FileNotFoundError:
            continue
        raise Refused(f"approved sensitive file inside a whole ignored output directory: {str(relative)!a}")


def archive(home, root, outputs, head, protected=()):
    """Only rename into a new private directory; no copy/delete fallback.

    Each output is reached from the checkout one folder at a time without
    following links and renamed through those folders' descriptors, so a
    folder swapped for a link after release checked it can't pull in a tree
    from outside the checkout. Only a failed move raises. Returns (archive,
    warning): the warning names anything added after the checks that makes
    the archive unsafe to use, or says the archive could not be verified."""
    check_protected(root, protected)
    destination = Path(tempfile.mkdtemp(prefix=f"outputs-{head[:12]}-", dir=home))
    for relative in outputs:
        target = destination / relative
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with safepath.parent(root, relative, what="output directory parent") as (source, name), \
                    safepath.directory(target.parent, what="archive folder") as folder:
                if not stat.S_ISDIR(safepath.lstat_at(source, name).st_mode):
                    raise OSError("output directory changed")
                safepath.rename_at(source, name, folder, target.name)
        except (OSError, Refused) as error:
            raise Refused(f"could not move {str(relative)!a}; check partial archive {destination}") from error
    # Everything has moved: from here on, the archive is the outcome and is
    # always returned. Checking it again where it now is catches what changed
    # after release's checks; a check that cannot finish says so instead.
    return destination, recheck(destination, outputs, protected)


def recheck(destination, outputs, protected=()):
    """A warning about the moved trees, or None when they are still plain output."""
    review = "Review the archive before using anything in it; never run git inside it."
    try:
        device = destination.stat().st_dev
        unsafe = {str(relative): unsafe_contents(destination / relative, device) for relative in outputs}
        check_protected(destination, protected)
    except Refused as error:
        return f"needs review after the move: {error}. {review}"
    except OSError as error:
        return f"could not be verified after the move ({error.strerror or error}). {review}"
    unsafe = {name: reason for name, reason in unsafe.items() if reason}
    if not unsafe:
        return None
    return ("changed after release checked it and now holds "
            + "; ".join(f"{name!a}: {reason}" for name, reason in sorted(unsafe.items())) + f". {review}")
