"""Recover one dependency directory without ever resetting a checkout."""

import json
import os
import re
import stat
import tempfile
from pathlib import Path

import components
import leftovers
import private_state
import python_env
import safepath
import snapshots
from discovery import Refused, place, with_device
from registry import write_json
from sync_verify import read, require


def stamp(root, part, like=None):
    """`like` is a saved stamp to compare with, whose form this one takes."""
    like = like or {}
    directory = components.dependency_path(root, part)
    if not os.path.lexists(directory):
        return None
    identity = components.identity(root, part, like.get("directory"))
    require(identity, "unrecognized dependency directory")
    if part == "python":
        runtime = python_env.snapshot(directory, like.get("runtime"))
        require(runtime and runtime["isolated"], "invalid virtual environment")
        return {"directory": identity, "tree": python_env.tree_stamp(directory, like.get("tree")), "runtime": runtime}
    return {"directory": identity, "tree": snapshots.directory_stamps(directory)[1]}


def private(reg, key, part):
    folder = (private_state.state_home() / "sync" / private_state.clone_id(reg.home.parent) / key / part)
    try:
        # macOS exposes temporary homes under both /var and /private/var.
        # Check the original components first, then compare canonical link targets.
        return private_state.private_folder(folder).resolve(strict=True)
    except private_state.UnsafeFolder as err:
        raise Refused("unsafe private dependency state directory") from err


def identity(path, like=None):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid(), "unsafe dependency directory")
    return place(info, like)


def contents(path, part, like=None):
    return python_env.tree_stamp(path, like) if part == "python" else snapshots.directory_stamps(path)[0]


def move(source, destination, expected):
    with safepath.directory(source.parent) as src, safepath.directory(destination.parent) as dst:
        with safepath.directory(source) as folder:
            info = os.fstat(folder)
            require(expected and expected == place(info, expected) and
                    leftovers.mount(folder) == leftovers.mount(src), "dependency folder changed or mounted")
        require(destination.name not in os.listdir(dst), "recovery destination is occupied")
        safepath.rename_at(src, source.name, dst, destination.name)
        require(identity(destination, expected) == expected, "directory changed during recovery")


class Backup:
    """Only private records can authorize changes to an existing installation.

    The registry holds a random transaction name, never an arbitrary path.
    Persist the intent before a manager can write. A later sync recovers only
    the same reservation, root and component, under the same command lock.
    """

    def __init__(self, reg, key, slot, part):
        self.root = Path(slot["path"])
        self.part = part
        self.target = self.root / ("node_modules" if part == "node" else ".venv")
        self.home = private(reg, key, part)
        self.record = self.home / "installation.json"
        self.binding = [str(self.root), identity(self.root), slot["lease"]]
        self.folder = None
        self.data = None

    def previous(self):
        if not os.path.lexists(self.record):
            return None
        saved = json.loads(read(self.home, self.record.name))
        require(saved["root"] == [str(self.root), identity(self.root, saved["root"][1])],
                "installation belongs to another directory")
        saved["root"] = self.binding[:2]
        # Bring a record from an older version up to date, but only if it still holds.
        before = saved["stamp"]
        if before["directory"][0] or with_device((before.get("runtime") or {}).get("interpreter")):
            if stamp(self.root, self.part, before) == before:
                saved["stamp"] = stamp(self.root, self.part)
        return saved

    def begin(self):
        self.folder = Path(tempfile.mkdtemp(dir=self.home, prefix="txn-"))
        self.data = {"binding": self.binding, "phase": "checking"}
        self.save()
        return self.folder.name

    def resume(self, name):
        require(re.fullmatch(r"txn-[a-z0-9_]+", name), "invalid sync recovery identifier")
        self.folder = self.home / name
        self.data = json.loads(read(self.folder, "journal.json"))
        root, place_then, lease = self.data["binding"]
        require([root, place_then, lease] == [str(self.root), identity(self.root, place_then), self.binding[2]],
                "sync recovery ownership mismatch")
        self.data["binding"] = self.binding
        for name in ("old", "backup", "output", "incomplete"):
            if self.data.get(name):
                self.data[name] = [0, self.data[name][1]]  # Older versions kept the device number too.

    def save(self):
        write_json(self.folder / "journal.json", self.data)

    def prepare(self, previous, clean):
        require(self.root.stat().st_dev == self.folder.stat().st_dev,
                "sync recovery requires private storage on the workspace filesystem")
        old = identity(self.target)
        require(old == (previous["stamp"]["directory"] if previous else None),
                "dependency directory changed before setup")
        require(identity(self.root) == self.binding[1], "workspace root changed before setup")
        self.data.update(old=old, previous=previous, clean=clean, phase="saving")
        self.save()
        if old:
            with safepath.directory(self.root) as parent, safepath.directory(self.target) as fd:
                mount = leftovers.mount(parent)
                require(leftovers.mount(fd) == mount and not leftovers.mounts(fd, mount),
                        "mount in dependencies")
            require(stamp(self.root, self.part) == previous["stamp"], "dependencies changed before backup")
            backup = self.folder / "original"
            if clean:
                move(self.target, backup, old)
            else:
                snapshots.copy_modules(self.target, backup, venv_backup=self.part == "python")
                require(stamp(self.root, self.part) == previous["stamp"], "dependencies changed during backup")
            self.data["backup"] = identity(backup)
            self.data["backup_tree"] = contents(backup, self.part)
        require(identity(self.target) == (None if clean else old), "unexpected installation destination")
        self.data["phase"] = "installing"
        self.save()

    def installed(self):
        """Bind subsequent verification and recovery to the manager's output."""
        self.data["output"] = identity(self.target)
        self.save()

    def publish(self, manager, context, fingerprint, evidence, sources=None):
        write_json(self.record, {"root": self.binding[:2], "manager": manager, "context": context,
                                 "fingerprint": fingerprint, "stamp": evidence, "sources": sources or {}})

    def rollback(self):
        data = self.data
        backup = self.folder / "original"
        failed = self.folder / "incomplete"
        if data["phase"] == "checking":
            return
        require(identity(self.root) == self.binding[1], "workspace changed during recovery")
        if data["phase"] == "saving":
            # Interrupted between moving an old tree and recording the move.
            if data["old"] and data["clean"] and identity(backup) == data["old"]:
                move(backup, self.target, data["old"])
            require(identity(self.target) == data["old"], "dependency root changed during backup")
            return
        require(data["phase"] in ("installing", "restoring"), "unknown recovery phase")
        actual = identity(self.target)
        if data["phase"] == "installing":
            if "output" in data:
                require(actual == data["output"], "manager output replaced; inspect manually")
            elif data["clean"]:
                # A hard kill can leave a new directory whose identity was
                # never recorded. Do not assume it belongs to the dead process.
                require(actual is None, "unidentified installation after interruption")
            if data["old"] and not data["clean"]:
                require(actual in (None, data["old"]), "dependency root replaced; inspect manually")
            data.update(phase="restoring", incomplete=actual)
            self.save()
        if data["incomplete"] and not os.path.lexists(failed):
            move(self.target, failed, data["incomplete"])
        if data["old"]:
            if os.path.lexists(backup):
                require(contents(backup, self.part, data["backup_tree"]) == data["backup_tree"], "recovery copy changed")
                move(backup, self.target, data["backup"])
            require(identity(self.target) == data["backup"], "could not confirm restored dependency directory")
            require(contents(self.target, self.part, data["backup_tree"]) == data["backup_tree"],
                    "restored dependencies changed")
            previous = data["previous"]
            previous["stamp"] = stamp(self.root, self.part)
            write_json(self.record, previous)
        else:
            require(identity(self.target) is None, "unexpected files at recovery destination")
            self.record.unlink(missing_ok=True)

    def cleanup(self):
        if (self.folder / "incomplete").exists():
            return f"review incomplete installation in {self.folder}"
        try:
            with safepath.directory(self.folder) as fd:
                leftovers.empty(fd, leftovers.mount(fd))
            self.folder.rmdir()
        except (OSError, Refused):
            return f"private recovery files retained in {self.folder}"
        return None
