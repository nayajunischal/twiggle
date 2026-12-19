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

ARCHIVE = re.compile(r"outputs-[0-9a-f]{1,12}-[a-z0-9_]{8}")  # tempfile.mkdtemp(prefix="outputs-<commit>-")


def size(fd):
    """Allocated bytes below the folder open at `fd`, without following links."""
    total = 0
    for name in os.listdir(fd):
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        total += info.st_blocks * 512
        if stat.S_ISDIR(info.st_mode):
            child = safepath.open_directory(name, fd, what="output archive")
            try:
                total += size(child)
            finally:
                os.close(child)
    return total


def scan(reg):
    """{name: record} of this clone's archives, oldest first."""
    found = {}
    try:
        with safepath.directory(reg.home, what="Twiggle folder") as home:
            for name in sorted(os.listdir(home)):
                if not ARCHIVE.fullmatch(name):
                    continue
                try:
                    info = os.stat(name, dir_fd=home, follow_symlinks=False)
                    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
                        continue
                    folder = safepath.open_directory(name, home, what="output archive")
                except (FileNotFoundError, Refused):
                    continue
                try:
                    record = {"id": name, "path": str(reg.home / name), "archived": int(info.st_mtime),
                              "identity": identity(os.fstat(folder))}
                    try:
                        record["allocated_bytes"] = size(folder)
                    except (OSError, Refused):
                        record["allocated_bytes"] = None  # Unreadable inside: shown, never pruned.
                finally:
                    os.close(folder)
                found[name] = record
    except FileNotFoundError:
        pass
    return dict(sorted(found.items(), key=lambda item: item[1]["archived"]))


def public(record):
    return {k: v for k, v in record.items() if k != "identity"}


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
                remove(home, record)
                report["removed"].append(record["id"])
            except FileNotFoundError:
                continue
            except (OSError, Refused) as error:
                report["skipped"].append({"id": record["id"], "reason": str(error)})
    return report


def remove(home, record):
    name, expected = record["id"], record["identity"]
    folder = safepath.open_directory(name, home, what="output archive")
    try:
        if identity(os.fstat(folder)) != expected:
            raise Refused("changed since it was inspected; left alone")
        root = mount(folder)
        mounted = mounts(folder, root)
        if mounted:
            raise Refused("has mount points inside; unmount and review: " + ", ".join(ascii(m) for m in mounted))
        empty(folder, root)
    finally:
        os.close(folder)
    if identity(os.stat(name, dir_fd=home, follow_symlinks=False)) != expected:
        raise Refused("replaced while it was emptied; left alone")
    os.rmdir(name, dir_fd=home)
