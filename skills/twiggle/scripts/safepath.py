"""Reach files below a trusted root without following links an agent swapped in.

A check by path name and a later action by path name can act on different
files: between the two, any folder on the path can be exchanged for a link
to somewhere else. These helpers walk one component at a time from a
directory descriptor, refusing every link, so the folder an action happens
in is the one that was checked. Actions then use that descriptor
(`dir_fd`, `src_dir_fd`, `dst_dir_fd`) instead of a path.
"""

import errno
import os
import stat
from contextlib import contextmanager
from pathlib import Path

from discovery import Refused

DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_CLOEXEC", 0)
LINKED = {errno.ELOOP, errno.ENOTDIR, errno.EMLINK}  # What O_NOFOLLOW reports for a link.


def parts(relative):
    relative = Path(relative)
    if relative.is_absolute() or not relative.parts or any(p in ("", ".", "..") for p in relative.parts):
        raise Refused(f"expected a plain relative path, not {str(relative)!a}")
    return relative.parts


def open_directory(name, dir_fd=None, *, what="folder"):
    """An O_NOFOLLOW directory descriptor; a link or non-folder is refused."""
    try:
        return os.open(name, DIRECTORY, dir_fd=dir_fd)
    except OSError as error:
        if error.errno in LINKED:
            raise Refused(f"linked or replaced {what}") from error
        raise


@contextmanager
def directory(root, relative=None, *, what="folder"):
    """Yield a descriptor for root/relative (root itself if relative is None),
    reached without following any link below root."""
    fd = open_directory(root, what=what)
    try:
        for part in parts(relative) if relative is not None else ():
            child = open_directory(part, fd, what=what)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def parent(root, relative, *, what="folder"):
    """Yield (descriptor of the parent folder, final name) for root/relative."""
    names = parts(relative)
    with directory(root, Path(*names[:-1]) if len(names) > 1 else None, what=what) as fd:
        yield fd, names[-1]


def lstat_at(dir_fd, name):
    return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)


@contextmanager
def open_file(dir_fd, name, *, what="file"):
    """Yield (descriptor, fstat) of a regular file in dir_fd, never through a link.
    Opening never blocks, so a FIFO swapped in is refused, not waited on."""
    try:
        fd = os.open(name, FILE, dir_fd=dir_fd)
    except OSError as error:
        if error.errno in LINKED:
            raise Refused(f"linked or replaced {what}") from error
        raise
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise Refused(f"expected a regular {what}")
        yield fd, info
    finally:
        os.close(fd)


def rename_at(src_fd, src_name, dst_fd, dst_name):
    """Rename between descriptors. Never follows a link: a link in place of
    the source is moved as a link, which callers detect afterwards."""
    os.rename(src_name, dst_name, src_dir_fd=src_fd, dst_dir_fd=dst_fd)
