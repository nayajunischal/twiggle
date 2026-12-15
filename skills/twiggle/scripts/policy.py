"""Bounded, clone-local demand history and idle retention decisions."""

import hashlib
import json
import os
import shutil
import time

POOL_LIMIT = 8
DAY = 86400


def npm_context():
    """Cheap allocation hint only. deps always checks the actual effective settings."""
    settings = {k: v for k, v in os.environ.items()
                if k.upper().startswith(("NPM_CONFIG_", "NODE_")) or k == "HOME"}
    # Agent hosts often prepend private helper directories to the same toolchain.
    for tool in ("node", "npm"):
        binary = shutil.which(tool)
        settings[tool] = os.path.realpath(binary) if binary else None
    return hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()


def predicted(history, fingerprint):
    cutoff = time.time() - DAY
    recent = [count for when, setup, count in history if when >= cutoff and setup == fingerprint]
    return min(4, max(recent, default=1))


def record_use(reg, slot, action):
    """Count real, overlapping npm users, not every checkout or prewarm."""
    fingerprint = slot["npm_fingerprint"]
    slot["npm_used"] = True
    count = sum(bool(s.get("lease") and s.get("npm_used") and
                     s.get("npm_fingerprint") == fingerprint) for s in reg.slots.values())
    now = int(time.time())
    reg.history = [row for row in reg.history if row[0] >= now - DAY][-63:]
    reg.history.append([now, fingerprint, count])
    reg.totals[action] = reg.totals.get(action, 0) + 1


def shared_install(reg, fingerprint):
    if predicted(reg.history, fingerprint) > 1:
        return True
    return sum(bool(s.get("lease") and not s.get("borrowed") and not s.get("cold")
                    and (not s.get("needs") or "node" in s["needs"] or s.get("npm_used"))
                    and s.get("setup") == fingerprint) for s in reg.slots.values()) > 1


def pressure(path):
    disk = shutil.disk_usage(path)
    return disk.free < min(5 * 1024**3, disk.total // 20)


def retirement(slots, low_disk):
    """Return oldest eligible IDs first. Lifecycle/ownership checks still run before removal."""
    now = time.time()
    managed = [(k, s) for k, s in slots.items() if not s.get("borrowed")]
    idle = [(k, s) for k, s in managed if not s.get("lease") and not s.get("pending")]
    idle.sort(key=lambda pair: (bool(pair[1].get("prepared") or pair[1].get("npm_key") or pair[1].get("components")),
                                pair[1]["updated"]))
    plan = {}
    for key, slot in idle:
        age = now - slot["updated"]
        if age >= 7 * DAY:
            plan[key] = "idle for seven days"
        elif low_disk and age >= 900:
            plan[key] = "low disk space"
        elif len(managed) >= POOL_LIMIT and age >= 3600:
            plan[key] = "pool at capacity"
    return plan
