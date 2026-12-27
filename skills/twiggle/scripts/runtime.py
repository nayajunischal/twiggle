"""Foreground live permits. Only advertise cooperating processes in this clone."""

import fcntl
import hashlib
import json
import re
import secrets
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from discovery import Refused, changes
from orchestration import budget
from policy import LIVE_MAX, live_limit
from registry import reserve

PRIORITIES = {"interactive": 10, "normal": 5, "background": 0}


def launch_key(lease, command, env, services=()):
    # Neither command arguments nor environment values belong in the inventory.
    return hashlib.sha256(json.dumps([lease, command, env, services], sort_keys=True).encode()).hexdigest()


def queue(reg, prune=False):
    """Called under the registry lock. A dead scheduler cannot hold up the queue."""
    rows = []
    for file in reg.home.glob("wait-*.json"):
        with file.open() as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                rows.append(json.load(stream))
            else:
                if prune:
                    file.unlink()
    return sorted(rows, key=lambda row: row["entered"] - PRIORITIES[row["priority"]])


def permit(reg, limit):
    """Count every held permit, even above a lowered limit, but hand out only
    permits within the configured range. Running work is never preempted."""
    free = None
    busy = 0
    capacity = live_limit(reg.root, fresh=True)
    for number in range(1, LIVE_MAX + 1):
        path = reg.home / f"live-{number}.lock"
        if number > capacity:
            busy += reg.held(path) if path.exists() else 0
            continue
        lock = reserve(path)
        if not lock:
            busy += 1
        elif free:
            lock.close()
        else:
            free = number, lock
    if free and busy >= min(limit, capacity):
        free[1].close()
        return None
    return free


def admit(reg, stack, key, token, wait, priority):
    """The caller holds its command lock. Never sleep under the registry lock."""
    entered = time.monotonic()
    ticket = reg.home / f"wait-{key}.json"
    guard = None
    refresh = 0
    limit = live_limit(reg.root)
    delay = 0.05
    try:
        while True:
            sample = False
            with reg.locked(load=False):
                if wait and time.monotonic() >= entered + wait:
                    raise Refused("timed out waiting for a live permit; lease retained", code="live_slots_full")
                rows = queue(reg, prune=True)
                if wait and guard is None:
                    guard = reserve(ticket)
                    if not guard:
                        raise Refused("another command is queued in this workspace")
                    guard.truncate(0)
                    json.dump({"id": key, "priority": priority, "entered": entered}, guard)
                    guard.flush()
                    rows = queue(reg)
                first = not rows or rows[0]["id"] == key
                # Only probe pressure if the head could actually get a permit.
                # Drop the lock for the probe, then recheck all conditions.
                if first and wait and time.monotonic() >= refresh:
                    sample = not all(reg.held(reg.home / f"live-{i}.lock") for i in range(1, live_limit(reg.root, fresh=True) + 1))
                elif first:
                    free = permit(reg, limit)
                    if free:
                        number, lock = free
                        stack.enter_context(lock)
                        lock.truncate(0)
                        if guard:
                            ticket.unlink()
                            guard.close()
                            guard = None
                        reg.load()
                        reg.find_lease(token)  # Recheck Git ownership after any wait.
                        return number, lock
                if not wait:
                    raise Refused("all live slots are busy or queued; retry with --wait SECONDS", code="live_slots_full")
            if sample:
                limit = budget(reg.root)["scheduled_limit"]
                refresh = time.monotonic() + 2
                continue
            delay = min(delay * 2, 0.2 if first else 0.5)
            time.sleep(min(delay, max(0, entered + wait - time.monotonic())))
    finally:
        if guard:
            with reg.locked(load=False):
                guard.close()
                ticket.unlink(missing_ok=True)


@contextmanager
def launch_folder(home):
    """A private folder for one launch. A process that outlives it can still be
    writing there, which must not turn a finished command into a failed one."""
    folder = tempfile.mkdtemp(dir=home, prefix="run-")
    try:
        yield folder
    finally:
        try:
            shutil.rmtree(folder)
        except OSError as error:
            print(f"twiggle: warning: could not remove {folder!a} ({error.strerror}); twiggle gc removes it later",
                  file=sys.stderr)


def prepare_live(reg, stack, key, path, env, launch, services, number, permit):
    state = Path(stack.enter_context(launch_folder(reg.home)))
    from leftovers import mark_launch

    mark_launch(state)  # Lets gc tell this folder from anything else named run-*.
    (state / "cache").mkdir()
    namespace = "tw" + secrets.token_hex(12) if services else f"twiggle-{key}-{state.name}"
    env.update(TWIGGLE_SLOT=str(number), PATCH_ENV_SLOT=str(number),
               TWIGGLE_NAMESPACE=namespace,
               TWIGGLE_CACHE_DIR=str(state / "cache"), TWIGGLE_DB_PATH=str(state / "app.sqlite"),
               TWIGGLE_PORT_FILE=str(state / "port"))
    # Let the server atomically bind an available port. Never probe and drop a socket.
    env.setdefault("PORT", "0")
    record = {"id": key, "state": state.name, "commit": reg.trees[str(path)]["HEAD"],
               "clean": not changes(path), "launch": launch, "services": services,
               "supervised": not reg.slots[key].get("borrowed")}
    permit.truncate(0)
    json.dump(record, permit)
    permit.flush()
    return state


def process_info(state):
    try:
        file = state / "process.json"
        if not state.is_symlink() and not file.is_symlink() and file.stat().st_size <= 1024:
            data = json.loads(file.read_text())
            if (isinstance(data, dict) and data.get("state") in ("running", "orphaned", "stopping")
                    and all(isinstance(data.get(k), int) for k in ("guardian_pid", "pid", "grace_s"))):
                # The app inherits the command lock and permit, never this one.
                with (state / "guardian.lock").open() as guard:
                    try:
                        fcntl.flock(guard, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    except BlockingIOError:
                        if (state / "stop").exists():
                            data["state"] = "stopping"
                        result = {k: data[k] for k in ("guardian_pid", "pid", "grace_s", "state")}
                        if data.get("routing") == "checked":
                            result["routing"] = "checked"
                        return result
                return {"state": "unattended"}
    except (OSError, ValueError):
        pass
    return {}


def discover_live(reg, key, slot, launch=None, *, stop=False):
    """A file alone is not a live permit. Confirm the lock and the starting revision."""
    for number in range(1, LIVE_MAX + 1):
        lock = reg.home / f"live-{number}.lock"
        if not lock.exists():
            continue
        with lock.open() as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
                continue
            except BlockingIOError:
                pass
            try:
                record = json.load(stream)
            except ValueError:  # Starting, or a permit held by a pre-Twiggle client.
                continue
        if record.get("id") != key:
            continue
        if launch and record.get("launch") != launch:
            raise Refused("running command or environment differs; cannot reuse preview")
        path = Path(slot["path"])
        matches = (record["clean"] and reg.trees[str(path)]["HEAD"] == record["commit"]
                   and not changes(path))
        result = {"slot": number, "commit": record["commit"], "revision_matches": matches}
        if record.get("services"):
            result["services"] = record["services"]
        if not re.fullmatch(r"run-[a-zA-Z0-9_-]+", record["state"]):
            raise Refused("invalid live state directory")
        state = reg.home / record["state"]
        result.update(process_info(state))
        if record.get("supervised"):
            result.setdefault("state", "starting")
        if stop:
            if slot.get("borrowed") or "guardian_pid" not in result:
                raise Refused("no supervised pool command on this lease")
            # A request belongs to exactly one random launch directory.
            # Only its guardian can signal its own unreaped child's group.
            try:
                with (state / "stop").open("x"):
                    pass
            except FileExistsError:
                pass
            return {"action": "stop_requested", "id": key, "slot": number}
        file = state / "port"
        try:
            if file.is_file() and not file.is_symlink() and file.stat().st_size <= 8:
                port = int(file.read_text())
                if 0 < port < 65536:
                    result["url"] = f"http://127.0.0.1:{port}"
        except (OSError, ValueError):
            pass  # Not ready, or the command has already stopped.
        return result
    return None


def stop_live(reg, token):
    with reg.locked(read_only=True):
        key, slot = reg.find_lease(token)
        if reg.busy(key):
            result = discover_live(reg, key, slot, stop=True)
            if result:
                return result
    raise Refused("no supervised pool command on this lease")


def reuse_live(reg, key, slot, launch):
    import socket
    from urllib.parse import urlsplit

    live = discover_live(reg, key, slot, launch)
    if (not live or not live["revision_matches"] or "url" not in live
            or live.get("state", "running") != "running"):
        raise Refused("no ready preview at the same clean revision")
    port = urlsplit(live["url"]).port
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            pass
    except OSError as error:
        raise Refused("preview port is no longer accepting connections") from error
    return {"action": "reused", "live": live}
