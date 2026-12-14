"""One private, replaceable dependency snapshot per clone."""

import ctypes
import errno
import fcntl
import os
import shutil
import sys
import tempfile
from pathlib import Path

from discovery import Refused

UNSUPPORTED = {errno.ENOTSUP, errno.ENOTTY, errno.EXDEV, errno.EINVAL, errno.ENOSYS}
if sys.platform == "darwin":
    _clonefile = ctypes.CDLL(None, use_errno=True).clonefile


def clone_file(source, destination):
    """Give the new file its own inode, sharing data blocks where supported."""
    if sys.platform == "darwin":
        # CLONE_NOFOLLOW: never dereference a link in place of a regular file.
        if _clonefile(os.fsencode(source), os.fsencode(destination), 1) != 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
    elif sys.platform.startswith("linux"):
        with open(source, "rb") as src, open(destination, "xb") as dst:
            fcntl.ioctl(dst, getattr(fcntl, "FICLONE", 0x40049409), src.fileno())
        shutil.copystat(source, destination)
    else:
        raise OSError(errno.ENOTSUP, "no clone support")


def copy_modules(source, destination):
    """Copy into a private staging area. Only internal relative links can relocate."""
    stats = {"cloned": 0, "copied": 0}
    if source.is_symlink() or not source.is_dir():
        raise Refused("expected a real node_modules directory")

    def validate(directory, entries):
        for name in entries:
            entry = Path(directory) / name
            if entry.is_symlink():
                link = Path(os.readlink(entry))
                # Only permit leading ".." components that stay inside this tree.
                # A path out and back via the old slot name would not relocate.
                parents = link.parts.count("..")
                if (link.is_absolute() or parents > len(entry.parent.relative_to(source).parts)
                        or ".." in link.parts[parents:]):
                    raise Refused("dependency link leaves node_modules")
                try:
                    target = entry.resolve(strict=True)
                except (OSError, RuntimeError) as error:
                    raise Refused("broken dependency link") from error
                if not target.is_relative_to(source):
                    raise Refused("dependency link leaves node_modules")
            elif not entry.is_dir() and not entry.is_file():
                raise Refused("unsupported special file in node_modules")
        return ()

    def copy(source_file, destination_file):
        try:
            clone_file(source_file, destination_file)
            stats["cloned"] += 1
        except OSError as error:
            if error.errno not in UNSUPPORTED:
                raise
            shutil.copy2(source_file, destination_file)
            stats["copied"] += 1

    shutil.copytree(source, destination, symlinks=True, ignore=validate, copy_function=copy)
    return stats


def matches(snapshot, key):
    if not os.path.lexists(snapshot):
        return False
    marker = snapshot / f"{snapshot.parent.name}-key"
    if snapshot.is_symlink() or marker.is_symlink() or not marker.is_file():
        raise Refused("cannot verify ownership of npm snapshot")
    return marker.read_text() == key


def publish(snapshot, modules, key):
    with tempfile.TemporaryDirectory(dir=snapshot.parent, prefix=".publish-") as temp:
        staged = Path(temp) / "new"
        staged.mkdir()
        stats = copy_modules(modules, staged / "node_modules")
        (staged / f"{snapshot.parent.name}-key").write_text(key)
        if snapshot.exists():
            snapshot.rename(Path(temp) / "previous")
        staged.rename(snapshot)
    return {"action": "installed", **stats}


def materialize(home, workspace, key, install):
    """Allow simultaneous restores but only one cold install, outside the registry lock."""
    snapshot = home / "npm-snapshot"
    modules = workspace / "node_modules"
    with (home / "npm-snapshot.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        if not matches(snapshot, key):
            # Another process may have published while we waited for the writer lock.
            fcntl.flock(lock, fcntl.LOCK_UN)
            fcntl.flock(lock, fcntl.LOCK_EX)
        if os.path.lexists(modules):
            raise Refused("node_modules already exists; inspect it before using run --prepare")
        if not matches(snapshot, key):
            install()
            return publish(snapshot, modules, key)
        with tempfile.TemporaryDirectory(dir=workspace.parent, prefix=".restore-") as temp:
            staged = Path(temp) / "node_modules"
            stats = copy_modules(snapshot / "node_modules", staged)
            if os.path.lexists(modules):
                raise Refused("node_modules appeared while restoring")
            staged.rename(modules)
        return {"action": "restored", **stats}
