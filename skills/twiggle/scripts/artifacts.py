"""Set whole ignored output trees aside without trusting them in the next task."""

import os
import stat
import subprocess
import tempfile
from pathlib import Path

from discovery import Refused, git_program

DEFAULTS = {"build", ".build", "dist", "target", "out", "coverage"}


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
                if entry.name.casefold() == ".git":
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
