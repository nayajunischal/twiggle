"""List and prune the build output archives that release keeps.

`release` moves ignored build outputs into `outputs-<commit>-<random>/` in
the clone's Twiggle folder (artifacts.archive) and never deletes them. They
can hold anything a build wrote, so removal is explicit, preview first, by
age only, and done the way `gc` removes launch folders: through descriptors
of the folder it inspected, never following a link or entering a mount.
"""

import os
import re
import stat
import time

import safepath
from discovery import Refused
from leftovers import empty, identity, mount, mounts

# Exactly what release creates: tempfile.mkdtemp(prefix=f"outputs-{head[:12]}-") with a full commit ID.
ARCHIVE = re.compile(r"outputs-[0-9a-f]{12}-[a-z0-9_]{8}")


def size(fd, root):
    """Allocated bytes below the folder open at `fd`, without following links.
    Refused at a folder on another mount than `root`: never walked into."""
    total = 0
    for name in os.listdir(fd):
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        total += info.st_blocks * 512
        if stat.S_ISDIR(info.st_mode):
            child = safepath.open_directory(name, fd, what="output archive")
            try:
                if mount(child) != root:
                    raise Refused("has a mount point inside; unmount and review")
                total += size(child, root)
            finally:
                os.close(child)
    return total


def state(info):
    """What must not change between the scan and the removal."""
    return [*identity(info), info.st_uid, info.st_mtime_ns]


def inspect(home, name, home_mount):
    """One archive's record, from the folder actually opened, or None."""
    try:
        folder = safepath.open_directory(name, home, what="output archive")
    except (FileNotFoundError, Refused):
        return None
    try:
        info = os.fstat(folder)  # Age, owner and identity all from this one folder.
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            return None
        record = {"id": name, "archived": int(info.st_mtime), "state": state(info)}
        try:
            root = mount(folder)
            if root != home_mount:
                raise Refused("is a mount point itself; unmount and review")
            record["allocated_bytes"] = size(folder, root)
        except (OSError, Refused) as error:
            # Shown, never pruned.
            record["allocated_bytes"] = None
            record["review"] = str(error)
        return record
    except FileNotFoundError:
        return None
    finally:
        os.close(folder)


def scan(reg):
    """{name: record} of this clone's archives, oldest first."""
    found = {}
    try:
        with safepath.directory(reg.home, what="Twiggle folder") as home:
            home_mount = mount(home)
            for name in sorted(os.listdir(home)):
                if ARCHIVE.fullmatch(name):
                    record = inspect(home, name, home_mount)
                    if record:
                        found[name] = dict(record, path=str(reg.home / name))
    except FileNotFoundError:
        pass
    return dict(sorted(found.items(), key=lambda item: item[1]["archived"]))


def public(record):
    return {k: v for k, v in record.items() if k != "state"}


def listing(reg):
    records = list(scan(reg).values())
    return {"archives": [public(r) for r in records],
            "allocated_bytes": sum(r["allocated_bytes"] or 0 for r in records)}


def prune(reg, days, apply):
    """Archives last changed more than `days` days ago; removed only with `apply`."""
    cutoff = time.time() - days * 86400
    records = scan(reg)
    chosen = [r for r in records.values() if r["archived"] < cutoff and r["allocated_bytes"] is not None]
    report = {"dry_run": not apply, "older_than_days": days, "kept": len(records) - len(chosen),
              "allocated_bytes": sum(r["allocated_bytes"] for r in chosen)}
    if not apply:
        report["archives"] = [public(r) for r in chosen]
        return report
    report["removed"], report["skipped"] = [], []
    with safepath.directory(reg.home, what="Twiggle folder") as home:
        for record in chosen:
            try:
                if remove(home, record):
                    report["removed"].append(record["id"])
            except (OSError, Refused) as error:  # Including anything that vanished inside it.
                report["skipped"].append({"id": record["id"], "reason": str(error)})
    return report


def remove(home, record):
    """True once removed; False only if it was already gone."""
    name, expected = record["id"], record["state"]
    try:
        folder = safepath.open_directory(name, home, what="output archive")
    except FileNotFoundError:
        return False
    try:
        # The folder opened now must be the one inspected, unchanged since:
        # same identity, owner and modification time, and on the Twiggle
        # folder's own mount.
        root = mount(folder)
        if state(os.fstat(folder)) != expected:
            raise Refused("changed since it was inspected; left alone")
        if root != mount(home):
            raise Refused("is a mount point itself; unmount and review")
        mounted = mounts(folder, root)
        if mounted:
            raise Refused("has mount points inside; unmount and review: " + ", ".join(ascii(m) for m in mounted))
        empty(folder, root)
    finally:
        os.close(folder)
    if identity(os.stat(name, dir_fd=home, follow_symlinks=False)) != expected[:2]:
        raise Refused("replaced while it was emptied; left alone")
    os.rmdir(name, dir_fd=home)
    return True
