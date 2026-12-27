"""One private, replaceable dependency snapshot per clone."""

import ctypes
import errno
import fcntl
import hashlib
import os
import stat
import sys
import tempfile
from pathlib import Path

import private_state
import safepath
from discovery import STAMP, Refused, with_device

UNSUPPORTED = {errno.ENOTSUP, errno.ENOTTY, errno.EXDEV, errno.EINVAL, errno.ENOSYS}
if sys.platform == "darwin":
    _libc = ctypes.CDLL(None, use_errno=True)
    _clonefile = _libc.clonefile
    _fclonefileat = getattr(_libc, "fclonefileat", None)  # macOS 10.12+


def clone_directory(source, destination):
    """APFS can clone an entire hierarchy in one call, without following links."""
    if sys.platform != "darwin":
        return False
    if _clonefile(os.fsencode(source), os.fsencode(destination), 1) == 0:
        return True
    code = ctypes.get_errno()
    if code in UNSUPPORTED and not os.path.lexists(destination):
        return False
    raise OSError(code, os.strerror(code))


def clone_from(fd, destination):
    """Give destination its own inode sharing fd's data blocks, where supported.
    The source is an open descriptor, so no link on its path is followed."""
    if sys.platform == "darwin" and _fclonefileat is not None:
        if _fclonefileat(fd, -2, os.fsencode(destination), 0) != 0:  # -2: AT_FDCWD on macOS.
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
    elif sys.platform.startswith("linux"):
        out = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.ioctl(out, getattr(fcntl, "FICLONE", 0x40049409), fd)
        except OSError:
            os.close(out)
            os.unlink(destination)  # Never leave a partial file for the copy fallback to trip on.
            raise
        os.close(out)
    else:
        raise OSError(errno.ENOTSUP, "no clone support")


def copy_from(fd, destination):
    out = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            while chunk:
                chunk = chunk[os.write(out, chunk):]
    finally:
        os.close(out)


def copy_metadata(info, destination):
    """What copystat kept that matters here (mode and times), taken from the
    already opened source, so nothing is looked up again by path. Set through
    a descriptor: glibc before 2.32 cannot chmod by path without following links."""
    fd = os.open(destination, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fchmod(fd, stat.S_IMODE(info.st_mode))
        os.utime(fd, ns=(info.st_atime_ns, info.st_mtime_ns))
    finally:
        os.close(fd)


def checked_link(source, entry, raw=None):
    """A link's text, if it stays inside source. `raw` is the text read
    through a folder descriptor; the text alone decides containment."""
    raw = os.readlink(entry) if raw is None else raw
    link = Path(raw)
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
    return raw


TOOL_CACHES = frozenset({".cache", ".vite"})


def directory_stamp(root):
    """Conservative deletion guard: names, inode identities and change times, not atimes."""
    return directory_stamps(root)[0]


def directory_stamps(root):
    """The deletion guard and the reuse guard from one walk. The reuse guard
    leaves out the build tools' own caches directly in node_modules (.cache,
    .vite), which ordinary test runs rewrite; everything npm installed counts.
    Change times cannot be set back, so neither can be matched after an edit."""
    if root.is_symlink() or not root.is_dir():
        raise Refused("expected a real node_modules directory")
    full, reuse = hashlib.sha256(), hashlib.sha256()
    device = root.stat().st_dev

    def walk(directory, digests):
        with os.scandir(directory) as entries:
            for entry in sorted(entries, key=lambda item: item.name):
                info = entry.stat(follow_symlinks=False)
                if info.st_dev != device or entry.name == ".git":
                    raise Refused("unexpected mount or repository inside node_modules")
                inner = (full,) if directory == str(root) and entry.name in TOOL_CACHES else digests
                identity = (info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                record = os.fsencode(entry.name) + b"\0" + repr(identity).encode()
                if entry.is_dir(follow_symlinks=False):
                    for digest in inner:
                        digest.update(record)
                    walk(entry.path, inner)
                    for digest in inner:
                        digest.update(b"\0")
                    continue
                if entry.is_symlink():
                    record += os.fsencode(checked_link(root, Path(entry.path))) + b"\0"
                elif not entry.is_file(follow_symlinks=False):
                    raise Refused("unsupported special file in node_modules")
                for digest in inner:
                    digest.update(record)

    walk(str(root), (full, reuse))
    return full.hexdigest(), reuse.hexdigest()


# Written into node_modules by ordinary test, build and dev-server runs.
PREPARED_CACHES = TOOL_CACHES | {".tmp", ".vite-temp"}


def contents_stamp(root, like=None):
    """Every name, link target and file identity in a node_modules folder that
    the project's own setup command filled, to compare before reuse. Unlike
    directory_stamps it accepts any layout, such as workspace links that leave
    the folder. Folder times are left out: only the caches above change them
    once every entry is counted.

    pnpm and Bun hard-link files from a shared store, and installing the same
    package elsewhere moves the change time of every such file. Those are held
    to their size and modification time, which an ordinary edit still moves.

    `like` is the saved stamp to compare with, whose form this one takes."""
    stamp = hashlib.sha256()
    device = with_device(like)

    def walk(directory, skip=frozenset()):
        with os.scandir(directory) as entries:
            for entry in sorted(entries, key=lambda item: item.name):
                if entry.name in skip:
                    continue
                info = entry.stat(follow_symlinks=False)
                stamp.update(os.fsencode(entry.name) + b"\0")
                if entry.is_dir(follow_symlinks=False):
                    stamp.update(repr((*([info.st_dev] if device else []), info.st_ino, info.st_mode)).encode() + b"\0")
                    walk(entry.path)
                    stamp.update(b"\0")
                    continue
                changed = None if info.st_nlink > 1 else info.st_ctime_ns
                stamp.update(repr((*([info.st_dev] if device else []), info.st_ino, info.st_mode, info.st_size,
                                   info.st_mtime_ns, changed)).encode() + b"\0")
                if entry.is_symlink():
                    stamp.update(os.fsencode(os.readlink(entry.path)) + b"\0")

    walk(str(root), PREPARED_CACHES)
    return ("" if device else STAMP) + stamp.hexdigest()


def copy_modules(source, destination, *, venv_backup=False):
    """Copy into a private staging area. Only internal relative links can relocate.

    The source is walked through folder descriptors that refuse links, and
    each file is copied from a descriptor opened without following links and
    confirmed to be a regular file. A file or folder swapped for a link (or a
    FIFO) during the copy is refused, never followed out of node_modules."""
    stats = {"cloned": 0, "copied": 0}
    root = safepath.open_directory(source, what="node_modules directory")
    os.close(root)  # Checked: a real folder, not a link. The walk reopens it.
    cloned_tree = clone_directory(source, destination)
    base = destination if cloned_tree else source

    def copy(src_fd, name, destination_file):
        with safepath.open_file(src_fd, name, what="dependency file") as (fd, info):
            try:
                clone_from(fd, destination_file)
                stats["cloned"] += 1
            except OSError as error:
                if error.errno not in UNSUPPORTED:
                    raise
                copy_from(fd, destination_file)
                stats["copied"] += 1
            copy_metadata(info, destination_file)

    def walk(src_fd, src_path, dst):
        if not cloned_tree:
            os.mkdir(dst)
        with os.scandir(src_fd) as entries:
            for entry in entries:
                dest = os.path.join(dst, entry.name)
                if entry.is_symlink():
                    raw = os.readlink(entry.name, dir_fd=src_fd)
                    # Interpreter links in a venv may be absolute. A private
                    # rollback copy preserves them verbatim and never runs them.
                    if not venv_backup:
                        raw = checked_link(base, src_path / entry.name, raw)
                    if not cloned_tree:
                        os.symlink(raw, dest)
                elif entry.is_dir(follow_symlinks=False):
                    child = safepath.open_directory(entry.name, src_fd, what="dependency folder")
                    try:
                        walk(child, src_path / entry.name, dest)
                    finally:
                        os.close(child)
                elif entry.is_file(follow_symlinks=False):
                    if cloned_tree:
                        stats["cloned"] += 1
                    else:
                        copy(src_fd, entry.name, dest)
                else:
                    raise Refused("unsupported special file in node_modules")
        if not cloned_tree:
            copy_metadata(os.fstat(src_fd), dst)

    # Validate the actual staged hierarchy before publishing or using it.
    with safepath.directory(base, what="node_modules directory") as fd:
        walk(fd, Path(base), destination)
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


def snapshot_folder(home):
    """This clone's private snapshot folder, outside .git where agents write."""
    folder = private_state.state_home() / "npm-snapshots" / private_state.clone_id(home.parent)
    try:
        return private_state.private_folder(folder)
    except private_state.UnsafeFolder as error:
        raise Refused(f"unsafe npm snapshot folder: {error}") from error


def materialize(home, workspace, key, install, *, publish_on_miss=True):
    """Allow simultaneous restores but only one cold install, outside the registry lock."""
    folder = snapshot_folder(home)
    snapshot = folder / "npm-snapshot"
    modules = workspace / "node_modules"
    with (folder / "npm-snapshot.lock").open("a") as lock:
        while True:
            fcntl.flock(lock, fcntl.LOCK_SH)
            if os.path.lexists(modules):
                raise Refused("node_modules already exists; inspect it before using run --prepare")
            if matches(snapshot, key):
                break
            fcntl.flock(lock, fcntl.LOCK_UN)
            if not publish_on_miss:
                install()
                return {"action": "installed", "cloned": 0, "copied": 0}
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not matches(snapshot, key):
                if os.path.lexists(modules):
                    raise Refused("node_modules appeared while waiting for setup")
                install()
                try:
                    return publish(snapshot, modules, key)
                except OSError as error:
                    # A full disk, say. The snapshot only saves the next task an install. This one is complete.
                    return {"action": "installed", "cloned": 0, "copied": 0,
                            "unpublished": error.strerror or str(error)}
            # A peer published while we waited. Rejoin the readers before copying.
            fcntl.flock(lock, fcntl.LOCK_UN)
        with tempfile.TemporaryDirectory(dir=workspace.parent, prefix=".restore-") as temp:
            staged = Path(temp) / "node_modules"
            stats = copy_modules(snapshot / "node_modules", staged)
            if os.path.lexists(modules):
                raise Refused("node_modules appeared while restoring")
            staged.rename(modules)
        return {"action": "restored", **stats}
