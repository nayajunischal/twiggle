"""Files a stopped Twiggle process can leave in the clone's Twiggle folder.

`twiggle mcp` drafts each task's hold and group record outside the slot's
hold folder and renames them in at once (mcp_server.launch); a server killed
between the two leaves the draft behind. `run --live` keeps each launch's
state (`stop` requests, port, cache, database) in a `run-*` folder that is
removed when the command ends; a killed command leaves it behind. Neither
holds anything once its owner is gone, but they accumulate. Only entries
that are older than GRACE, unlocked and unreferenced are named, and only
`gc --apply` removes them.
"""

import json
import os
import re
import shutil
import stat
import time

import safepath
from discovery import Refused
from policy import LIVE_MAX
from registry import HoldFile, hold_folder

DRAFT = re.compile(r"\.([0-9a-f]{16})-(run-[0-9a-f]{16})\.(hold|pgid)")
LAUNCH = re.compile(r"run-[A-Za-z0-9_]+")
GRACE = 600  # Seconds. A draft lives for milliseconds, an unused launch folder for one start.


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
                info = os.stat(name, dir_fd=holds, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or not old(info, now):
                    continue
                key, stem, kind = match.groups()
                if HoldFile(holds, name).held() or (kind == "pgid" and published_hold(reg, key, stem)):
                    continue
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


def live_states(reg):
    """Launch folders named by held live permits, or None if a held permit
    cannot be read yet (a command is starting): then nothing is stale."""
    names = set()
    with safepath.directory(reg.home, what="Twiggle folder") as home:
        for number in range(1, LIVE_MAX + 1):
            permit = HoldFile(home, f"live-{number}.lock")
            try:
                if not permit.held():
                    continue
                record = json.loads(permit.read_bytes(65536))
                names.add(record["state"])
            except (OSError, ValueError, KeyError, TypeError, Refused):
                return None
    return names


def launches(reg, now):
    """Names of `run-*` folders whose command is gone."""
    live = live_states(reg)
    if live is None:
        return []
    found = []
    with safepath.directory(reg.home, what="Twiggle folder") as home:
        for name in sorted(os.listdir(home)):
            if not LAUNCH.fullmatch(name) or name in live:
                continue
            info = os.stat(name, dir_fd=home, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or not old(info, now):
                continue
            folder = safepath.open_directory(name, home, what="launch folder")
            try:
                if HoldFile(folder, "guardian.lock").held():
                    continue
            except Refused:
                continue
            finally:
                os.close(folder)
            found.append(name)
    return found


def find(reg):
    now = time.time()
    return {"drafts": drafts(reg, now), "launches": launches(reg, now)}


def remove(reg):
    """Remove what `find` names now. Returns (removed, skipped)."""
    removed, skipped = [], []
    found = find(reg)
    for name in found["drafts"]:
        try:
            with hold_folder(reg.home) as holds:
                HoldFile(holds, name).unlink(missing_ok=True)
            removed.append("holds/" + name)
        except (OSError, Refused) as error:
            skipped.append({"leftover": "holds/" + name, "reason": str(error)})
    for name in found["launches"]:
        if not shutil.rmtree.avoids_symlink_attacks:
            skipped.append({"leftover": name, "reason": "this platform cannot remove folders safely; delete it by hand"})
            continue
        try:
            # The fd-based removal never follows a link, also one swapped in now.
            shutil.rmtree(reg.home / name)
            removed.append(name)
        except OSError as error:
            skipped.append({"leftover": name, "reason": str(error)})
    return removed, skipped
