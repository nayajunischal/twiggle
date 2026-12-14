"""A single writer for each Git common directory; long-running tests use separate locks."""

import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from discovery import Refused, git, worktrees


def write_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)


def reserve(path):
    """Return an open lock descriptor. Closing the last copy releases the lock."""
    stream = path.open("a")
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        stream.close()
        return None
    return stream


class Registry:
    def __init__(self, directory):
        if any(os.getenv(key) for key in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE",
                                         "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")):
            raise Refused("unset Git directory and index overrides first")
        paths = git(directory, "rev-parse", "--path-format=absolute", "--show-toplevel",
                    "--git-common-dir").split("\n")
        if len(paths) == 2:
            root, common = paths
        else:  # rev-parse has no NUL delimiter; a path may itself contain a newline.
            root = git(directory, "rev-parse", "--show-toplevel")
            common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
        self.root = Path(root)
        self.home = Path(common).resolve() / "twiggle"
        # Keep existing leases, live permits and worktree markers in the same lock domain.
        legacy = self.home.with_name("patch-env")
        if os.path.lexists(legacy):
            if os.path.lexists(self.home):
                raise Refused("two workspace registries found; reconcile reservations before use")
            self.home = legacy
        if self.home.is_symlink():
            raise Refused("registry cannot be a symlink")
        self.file = self.home / "registry.json"

    @contextmanager
    def locked(self, read_only=False):
        lock = self.home / "registry.lock"
        if not read_only:
            self.home.mkdir(exist_ok=True, mode=0o700)
        if read_only and not lock.exists():
            if self.file.exists():
                raise Refused("registry lock file missing")
            self.load()
            yield
            return
        with lock.open("r" if read_only else "a") as stream:
            fcntl.flock(stream, fcntl.LOCK_SH if read_only else fcntl.LOCK_EX)
            self.load()
            yield

    def load(self):
        self.trees = worktrees(self.root)
        self.primary = Path(next(iter(self.trees)))
        self.slots = {}
        if self.file.exists():
            data = json.loads(self.file.read_text())
            if data.get("version") != 1 or not isinstance(data.get("slots"), dict):
                raise Refused("unknown registry format")
            self.slots = data["slots"]

    def save(self):
        write_json(self.file, {"version": 1, "slots": self.slots})

    def begin_setup(self, slot):
        """An interrupted or failed install must not inherit a previous success."""
        for field in ("prepared", "npm_key", "npm_inode"):
            slot.pop(field, None)
        self.save()

    @contextmanager
    def transition(self, key, slot, operation):
        """Journal before Git writes. Roll back bookkeeping only on an unchanged checkout."""
        previous = self.slots.get(key)
        path = slot["path"]
        before = self.trees.get(path)
        self.slots[key] = {**slot, "pending": operation}
        self.save()
        try:
            yield
        except (Refused, OSError):
            after = worktrees(self.root).get(path)
            if before == after and (before or not os.path.lexists(path)):
                if previous is None:
                    del self.slots[key]
                else:
                    self.slots[key] = previous
                self.save()
            raise
        self.slots[key] = slot

    def find_lease(self, token):
        for key, slot in self.slots.items():
            if token and slot.get("lease") == token:
                if slot.get("pending"):
                    raise Refused("interrupted transition; inspect the checkout manually")
                self.identify(key, slot)
                if self.trees[slot["path"]].get("branch") != "refs/heads/" + slot["branch"]:
                    raise Refused("branch changed since acquisition; inspect the checkout")
                return key, slot
        raise Refused("unknown or expired lease; do not use the old workspace path")

    def identify(self, key, slot):
        """A directory name alone is insufficient: another tool could replace the tree."""
        path = Path(slot["path"])
        info = self.trees.get(str(path))
        if slot.get("pending") or not info or not path.is_dir():
            raise Refused("interrupted transition or missing worktree")
        if info.get("locked") or info.get("prunable") or path.resolve() != path:
            raise Refused("worktree locked, prunable or moved")
        gitdir = Path(slot["gitdir"])
        if git(path, "rev-parse", "--show-toplevel", "--absolute-git-dir") != f"{path}\n{gitdir}":
            raise Refused("worktree registration changed")
        if not slot.get("borrowed"):
            marker = gitdir / f"{self.home.name}-id"
            if path == self.primary or not marker.is_file() or marker.read_text() != key:
                raise Refused("cannot prove pool ownership")
        return info

    def command_lock(self, key):
        return self.home / f"{key}.run"

    def busy(self, key):
        path = self.command_lock(key)
        if not path.exists():
            return False
        stream = reserve(path)
        if stream is None:
            return True
        stream.close()
        return False
