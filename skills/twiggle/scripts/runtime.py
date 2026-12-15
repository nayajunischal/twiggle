"""Foreground live permits. Only advertise cooperating processes in this clone."""

import fcntl
import hashlib
import json
import secrets
import tempfile
from pathlib import Path

from discovery import Refused, changes
from registry import reserve

LIVE_LIMIT = 3


def launch_key(lease, command, env, services=()):
    # Neither command arguments nor environment values belong in the inventory.
    return hashlib.sha256(json.dumps([lease, command, env, services], sort_keys=True).encode()).hexdigest()


def start_live(reg, stack, key, path, env, launch, services=()):
    for number in range(1, LIVE_LIMIT + 1):
        permit = reserve(reg.home / f"live-{number}.lock")
        if permit:
            stack.enter_context(permit)
            break
    else:
        raise Refused("all three live slots are busy; retry after one exits")

    state = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=reg.home, prefix="run-")))
    (state / "cache").mkdir()
    namespace = "tw" + secrets.token_hex(12) if services else f"twiggle-{key}-{state.name}"
    env.update(TWIGGLE_SLOT=str(number), PATCH_ENV_SLOT=str(number),
               TWIGGLE_NAMESPACE=namespace,
               TWIGGLE_CACHE_DIR=str(state / "cache"), TWIGGLE_DB_PATH=str(state / "app.sqlite"),
               TWIGGLE_PORT_FILE=str(state / "port"))
    # Let the server atomically bind an available port. Never probe and drop a socket.
    env.setdefault("PORT", "0")
    record = {"id": key, "state": state.name, "commit": reg.trees[str(path)]["HEAD"],
              "clean": not changes(path), "launch": launch, "services": services}
    permit.truncate(0)
    json.dump(record, permit)
    permit.flush()
    return permit.fileno()


def discover_live(reg, key, slot, launch=None):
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
        if launch and record.get("launch") != launch:
            raise Refused("running command or environment differs; cannot reuse preview")
        path = Path(slot["path"])
        matches = (record["clean"] and reg.trees[str(path)]["HEAD"] == record["commit"]
                   and not changes(path))
        result = {"slot": number, "commit": record["commit"], "revision_matches": matches}
        if record.get("services"):
            result["services"] = record["services"]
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


def reuse_live(reg, key, slot, launch):
    import socket
    from urllib.parse import urlsplit

    live = discover_live(reg, key, slot, launch)
    if not live or not live["revision_matches"] or "url" not in live:
        raise Refused("no ready preview at the same clean revision")
    port = urlsplit(live["url"]).port
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            pass
    except OSError as error:
        raise Refused("preview port is no longer accepting connections") from error
    return {"action": "reused", "live": live}
