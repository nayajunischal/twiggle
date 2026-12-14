"""Foreground live permits. Only advertise cooperating processes in this clone."""

import fcntl
import json
import tempfile
from pathlib import Path

from discovery import Refused, changes
from registry import reserve

LIVE_LIMIT = 3


def start_live(reg, stack, key, path, env):
    for number in range(1, LIVE_LIMIT + 1):
        permit = reserve(reg.home / f"live-{number}.lock")
        if permit:
            stack.enter_context(permit)
            break
    else:
        raise Refused("all three live slots are busy; retry after one exits")

    state = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=reg.home, prefix="run-")))
    (state / "cache").mkdir()
    env.update(TWIGGLE_SLOT=str(number), PATCH_ENV_SLOT=str(number),
               TWIGGLE_NAMESPACE=f"twiggle-{key}-{state.name}",
               TWIGGLE_CACHE_DIR=str(state / "cache"), TWIGGLE_DB_PATH=str(state / "app.sqlite"),
               TWIGGLE_PORT_FILE=str(state / "port"))
    # Let the server atomically bind an available port. Never probe and drop a socket.
    env.setdefault("PORT", "0")
    record = {"id": key, "state": state.name, "commit": reg.trees[str(path)]["HEAD"],
              "clean": not changes(path)}
    permit.truncate(0)
    json.dump(record, permit)
    permit.flush()
    return permit.fileno()


def discover_live(reg, key, slot):
    """A file alone is not a live permit. Confirm the lock and the starting revision."""
    for number in range(1, LIVE_LIMIT + 1):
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
        path = Path(slot["path"])
        matches = (record["clean"] and reg.trees[str(path)]["HEAD"] == record["commit"]
                   and not changes(path))
        result = {"slot": number, "commit": record["commit"], "revision_matches": matches}
        file = reg.home / record["state"] / "port"
        try:
            if file.is_file() and not file.is_symlink() and file.stat().st_size <= 8:
                port = int(file.read_text())
                if 0 < port < 65536:
                    result["url"] = f"http://127.0.0.1:{port}"
        except (OSError, ValueError):
            pass  # Not ready, or the command has already stopped.
        return result
    return None
