"""Files a stopped Twiggle process can leave in the clone's Twiggle folder.

`twiggle mcp` drafts each task's hold and group record outside the slot's
hold folder and renames them in at once (mcp_server.launch); a server killed
between the two leaves the draft behind. `run --live` keeps each launch's
state (`stop` requests, port, cache, database) in a `run-*` folder that is
removed when the command ends; a killed command leaves it behind. Neither
holds anything once its owner is gone, but they accumulate.

Only entries older than GRACE that no lock or live permit holds are named,
and a launch folder only if it carries the marker Twiggle writes when it
creates one (runtime.prepare_live). Other `run-*` folders are listed for a
person to review and never removed. Only `gc --apply` removes anything, and
it deletes a launch folder's contents through a descriptor of the very
folder it inspected, never by following a link.
"""

import json
import os
import re
import stat
import sys
import time

import safepath
from discovery import Refused
from policy import LIVE_MAX
from registry import HoldFile, hold_folder

DRAFT = re.compile(r"\.([0-9a-f]{16})-(run-[0-9a-f]{16})\.(hold|pgid)")
LAUNCH = re.compile(r"run-[a-z0-9_]{8}")  # tempfile.TemporaryDirectory(prefix="run-")
MARKER = "twiggle-launch"
GRACE = 600  # Seconds. A draft lives for milliseconds, an unused launch folder for one start.


def mark_launch(folder):
    """Called by the creator of a launch folder, before anything else uses it."""
    os.close(os.open(folder / MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))


def old(info, now):
    return now - max(info.st_mtime, info.st_ctime) > GRACE


def drafts(reg, now):
    """Names under holds/ of drafts no running server can still publish."""
    found = []
    try:
        with hold_folder(reg.home) as holds:
            for name in sorted(os.listdir(holds)):
                match = DRAFT.fullmatch(name)
                if not match:
                    continue
                try:
                    info = os.stat(name, dir_fd=holds, follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or not old(info, now):
                        continue
                    key, stem, kind = match.groups()
                    if HoldFile(holds, name).held() or (kind == "pgid" and published_hold(reg, key, stem)):
                        continue
                except (FileNotFoundError, Refused):
                    continue  # Published or removed meanwhile.
                found.append(name)
    except FileNotFoundError:
        pass
    return found


def published_hold(reg, key, stem):
    try:
        with hold_folder(reg.home, key) as folder:
            return HoldFile(folder, f"{stem}.hold").held()
    except FileNotFoundError:
        return False


def live_states(home):
    """Launch folders named by held live permits, or None if a held permit
    cannot be read yet (a command is starting): then nothing is stale."""
    names = set()
    for number in range(1, LIVE_MAX + 1):
        permit = HoldFile(home, f"live-{number}.lock")
        try:
            if not permit.held():
                continue
            record = json.loads(permit.read_bytes(65536))
            names.add(record["state"])
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError, Refused):
            return None
    return names


def identity(info):
    return [info.st_dev, info.st_ino]


def inspect_launch(home, name, now):
    """(verdict, identity) for one `run-*` entry: "stale", "review" or None
    (in use, too recent, not a folder, or gone)."""
    try:
        info = os.stat(name, dir_fd=home, follow_symlinks=False)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            return None, None
        folder = safepath.open_directory(name, home, what="launch folder")
    except (FileNotFoundError, Refused):
        return None, None
    try:
        opened = os.fstat(folder)
        if identity(opened) != identity(info) or not old(opened, now):
            return None, None
        try:
            marker = os.stat(MARKER, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            return "review", None  # Not a folder Twiggle can tell it created.
        if not stat.S_ISREG(marker.st_mode) or marker.st_uid != os.getuid():
            return "review", None
        if HoldFile(folder, "guardian.lock").held():
            return None, None
        return "stale", identity(opened)
    except (FileNotFoundError, Refused):
        return None, None
    finally:
        os.close(folder)


def launches(reg, now):
    """{"stale": {name: identity}, "review": [name]} for `run-*` folders whose command is gone."""
    result = {"stale": {}, "review": []}
    try:
        with safepath.directory(reg.home, what="Twiggle folder") as home:
            live = live_states(home)
            if live is None:
                return result
            for name in sorted(os.listdir(home)):
                if not LAUNCH.fullmatch(name) or name in live:
                    continue
                verdict, found = inspect_launch(home, name, now)
                if verdict == "stale":
                    result["stale"][name] = found
                elif verdict == "review":
                    result["review"].append(name)
    except FileNotFoundError:
        pass  # No Twiggle folder yet: nothing was left.
    return result


def find(reg):
    """What `gc` reports: drafts, launch folders it may remove, and `run-*`
    folders without Twiggle's marker, which only a person should remove."""
    now = time.time()
    folders = launches(reg, now)
    found = {"drafts": drafts(reg, now), "launches": sorted(folders["stale"])}
    if folders["review"]:
        found["review"] = folders["review"]
    return found


def mount_id(fd):
    """Linux's ID of the mount an open descriptor is on, which also tells a
    bind mount of the same file system apart; None where there is none to read."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        with open(f"/proc/self/fdinfo/{fd}", "rb") as info:
            for line in info:
                if line.startswith(b"mnt_id:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    raise Refused("cannot tell which mount a launch folder is on; left alone")


def mount(fd):
    """What must match for a folder to be on the launch root's own mount."""
    return os.fstat(fd).st_dev, mount_id(fd)


def mounts(fd, root, where=""):
    """Paths of folders under the folder open at `fd` on another mount than
    `root` (mount points, bind mounts included). Nothing below one is removed."""
    found = []
    for name in sorted(os.listdir(fd)):
        if not stat.S_ISDIR(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode):
            continue
        child = safepath.open_directory(name, fd, what="launch folder")
        try:
            if mount(child) != root:
                found.append(where + name)
            else:
                found.extend(mounts(child, root, where + name + "/"))
        finally:
            os.close(child)
    return found


def empty(fd, root, keep=()):
    """Remove everything inside the folder open at `fd` except `keep`, never
    following a link and never entering another mount."""
    for name in os.listdir(fd):
        if name in keep:
            continue
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            child = safepath.open_directory(name, fd, what="launch folder")
            try:
                if mount(child) != root:
                    raise Refused(f"a mount point appeared in the launch folder: {name!a}; left alone")
                empty(child, root)
            finally:
                os.close(child)
            os.rmdir(name, dir_fd=fd)
        else:
            os.unlink(name, dir_fd=fd)


def remove(reg):
    """Remove what `find` names now. Returns (removed, skipped). Both scans
    finish before anything changes, and every outcome so far is returned."""
    removed, skipped = [], []
    now = time.time()
    try:
        names = drafts(reg, now)
        stale = launches(reg, now)["stale"]
    except (OSError, Refused) as error:
        return removed, [{"leftover": "scan", "reason": str(error)}]
    for name in names:
        try:
            with hold_folder(reg.home) as holds:
                HoldFile(holds, name).unlink(missing_ok=True)
            removed.append("holds/" + name)
        except (OSError, Refused) as error:
            skipped.append({"leftover": "holds/" + name, "reason": str(error)})
    if not stale:
        return removed, skipped
    try:
        with safepath.directory(reg.home, what="Twiggle folder") as home:
            for name, expected in stale.items():
                remove_launch(home, name, expected, removed, skipped)
    except (OSError, Refused) as error:
        skipped.append({"leftover": "launch folders", "reason": str(error)})
    return removed, skipped


def remove_launch(home, name, expected, removed, skipped):
    try:
        folder = safepath.open_directory(name, home, what="launch folder")
    except FileNotFoundError:
        return
    except (OSError, Refused) as error:
        skipped.append({"leftover": name, "reason": str(error)})
        return
    try:
        # The folder opened now must be the one inspected, and still unused.
        if identity(os.fstat(folder)) != expected or HoldFile(folder, "guardian.lock").held():
            skipped.append({"leftover": name, "reason": "changed since it was inspected; left alone"})
            return
        root = mount(folder)
        mounted = mounts(folder, root)
        if mounted:
            skipped.append({"leftover": name, "reason": "has mount points inside; unmount and review: "
                            + ", ".join(ascii(m) for m in mounted)})
            return
        # The marker goes last, so an interrupted removal is still recognized next time.
        empty(folder, root, keep=(MARKER,))
        os.unlink(MARKER, dir_fd=folder)
    except (OSError, Refused) as error:
        skipped.append({"leftover": name, "reason": str(error)})
        return
    finally:
        os.close(folder)
    try:
        if identity(os.stat(name, dir_fd=home, follow_symlinks=False)) != expected:
            raise Refused("replaced while it was emptied; left alone")
        os.rmdir(name, dir_fd=home)  # Only an empty folder: a filled replacement never goes.
        removed.append(name)
    except (OSError, Refused) as error:
        skipped.append({"leftover": name, "reason": str(error)})
