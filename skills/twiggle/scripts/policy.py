"""Bounded, clone-local demand history and idle retention decisions."""

import hashlib
import json
import os
import shutil
import subprocess
import time

POOL_LIMIT = 8  # Default managed worktrees per clone; override with twiggle.poolLimit.
LIVE_LIMIT = 3  # Default live permits per clone; override with twiggle.liveLimit.
LIVE_MAX = 8  # Observers scan every possible permit, even after the limit is lowered.
LIMITS = {"pool": (POOL_LIMIT, 1, 32), "live": (LIVE_LIMIT, 1, LIVE_MAX)}
PRESETS = {"light": (4, 2), "standard": (POOL_LIMIT, LIVE_LIMIT), "power": (12, 4), "heavy": (16, 6)}
DAY = 86400
_limits = {}


def limits(root, *, fresh=False):
    """Clone-local capacity from Git config, validated. Cached per process unless
    fresh: a long-lived scheduler must see a limit the user changes meanwhile."""
    key = os.fspath(root)
    if key not in _limits or fresh:
        _limits[key] = read_limits(root)
    return _limits[key]


def read_limits(root, *, replacing=(), config=None):
    """Validate effective values, allowing settings to repair malformed local keys."""
    from discovery import SAFE_GIT, Refused, git_program
    values = {name: default for name, (default, _, _) in LIMITS.items()}
    result = subprocess.run([git_program(), *SAFE_GIT, "-C", root, "config", "--null", "--show-scope", "--show-origin",
                             "--get-regexp", r"^twiggle\.(pool|live)limit$"], capture_output=True, check=False)
    if result.returncode not in (0, 1):
        raise Refused("could not read twiggle.poolLimit or twiggle.liveLimit")
    fields = os.fsdecode(result.stdout).split("\0")
    for i in range(0, len(fields) - 1, 3):
        scope, origin, entry = fields[i:i + 3]
        name, _, raw = entry.partition("\n")
        kind = name.removeprefix("twiggle.").removesuffix("limit")
        if kind in replacing:
            if scope == "local":
                if not os.path.samefile(os.path.join(root, origin.removeprefix("file:")), config):
                    raise Refused(f"twiggle.{kind}Limit is managed by an included Git config")
                continue
            if scope in ("worktree", "command"):
                raise Refused(f"remove the {scope} override for twiggle.{kind}Limit first")
        _, low, high = LIMITS[kind]
        if not (raw.strip().isdecimal() and low <= int(raw) <= high):
            raise Refused(f"twiggle.{kind}Limit must be a whole number from {low} to {high}")
        values[kind] = int(raw)
    return values


def pool_limit(root):
    return limits(root)["pool"]


def live_limit(root, *, fresh=False):
    return limits(root, fresh=fresh)["live"]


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


def retirement(slots, low_disk, capacity=POOL_LIMIT):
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
        elif len(managed) >= capacity and age >= 3600:
            plan[key] = "pool at capacity"
    return plan
