"""Set whole ignored output trees aside without trusting them in the next task."""

import os
import stat
import subprocess
import tempfile
from pathlib import Path

from discovery import Refused, git_program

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

Ignored .env files
  Get explicit approval first. From the primary checkout, review:
    twiggle sensitive show
  To replace the clone's approved list with just the root .env:
    twiggle sensitive set .env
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
        result = subprocess.run([git_program(), "-C", str(root), "config", "--local", "-z",
                                 "--get-all", "twiggle.outputDirectory"], capture_output=True, check=False)
        if result.returncode != 0 or os.fsencode(relative) not in result.stdout.split(b"\0"):
            return False
    directory = root / relative
    if relative.is_absolute() or ".." in relative.parts or directory.is_symlink() or directory.resolve() != directory:
        return False
    # Reject nested repositories, mounts, links and special files. Don't read contents.
    device = root.stat().st_dev
    pending = [directory]
    while pending:
        current = pending.pop()
        info = current.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_dev != device:
            return False
        with os.scandir(current) as entries:
            for entry in entries:
                name = entry.name.casefold()
                if name in (".git", ".env") or name.startswith(".env."):
                    return False
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    pending.append(Path(entry.path))
                elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    return False
    return True


def archive(home, root, outputs, head):
    """Only rename into a new private directory; no copy/delete fallback."""
    destination = Path(tempfile.mkdtemp(prefix=f"outputs-{head[:12]}-", dir=home))
    for relative in outputs:
        source = root / relative
        target = destination / relative
        try:
            if source.resolve() != source or not source.is_dir():
                raise OSError("output directory changed")
            target.parent.mkdir(parents=True, exist_ok=True)
            source.rename(target)
        except OSError as error:
            raise Refused(f"could not move {str(relative)!a}; check partial archive {destination}") from error
    return destination
