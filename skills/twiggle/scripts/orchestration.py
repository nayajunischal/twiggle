"""Local task hints and resource budgets. Neither starts project code or Docker."""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

from discovery import kind_of
from policy import LIVE_LIMIT, live_limit, pressure


def scoped_needs(text, kinds, profile):
    """Select the closest locked ancestor of each repository-relative path."""
    available = profile["component_fingerprints"]
    if not any(":" in key for key in available):
        return sorted(kinds.intersection(available))
    selected = set()
    for token in re.findall(r"[\w@./+-]+", text):
        path = token.removeprefix("./").rstrip("/")
        if path.startswith("/") or ".." in path.split("/"):
            continue
        for kind in kinds or ("node", "python"):
            folder = path
            while folder:
                key = f"{kind}:{folder}"
                if key in available:
                    selected.add(key)
                    break
                folder = folder.rpartition("/")[0]
    # Do not rank with a root cache that only exists in a sibling app.
    root_inputs = {kind_of(p) for p in profile["inputs"] if "/" not in p and not p.startswith(".")}
    for kind in kinds.intersection(available):
        if kind in root_inputs and not any(key.startswith(kind + ":") for key in selected):
            selected.add(kind)
    return sorted(selected)


def classify(text, profile):
    """Infer an allocation preference only. Never store the prompt or authorize a command."""
    words = set(re.findall(r"[a-z0-9]+", text.lower()))
    available = profile["component_fingerprints"]
    full = bool(words & {"fullstack", "e2e", "playwright"} or {"full", "stack"} <= words)
    front = bool(words & {"frontend", "ui", "react", "vite", "browser", "css", "tsx", "jsx"})
    back = bool(words & {"backend", "api", "fastapi", "migration", "migrations", "postgres", "redis", "worker", "celery"})
    node = front or bool(words & {"node", "npm", "typescript", "javascript", "ts", "js"})
    python = bool(words & {"python", "pytest", "py", "fastapi", "uv", "celery"})
    source = bool(words & {"readme", "docs", "documentation", "runbook", "markdown", "typo", "md"})
    if source and not (full or words & {"test", "tests", "check", "build", "preview", "run"}):
        return {"tier": "source", "cold": True, "needs": []}
    kinds = set()
    if node or full:
        kinds.add("node")
    if python or full or (back and not node) or (back and front):
        kinds.add("python")
    if back and "python" not in available:
        kinds.add("node")
    needs = scoped_needs(text, kinds, profile)
    tier = ("full" if full or (front and back) else "backend" if back else
            "dependencies" if kinds or needs else "unspecified")
    return {"tier": tier, "cold": False, "needs": needs}


def memory_pressure():
    try:
        if sys.platform == "darwin":
            level = subprocess.check_output(["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
                                            stderr=subprocess.DEVNULL, timeout=1)
            return {1: False, 2: True, 4: True}.get(int(level))
        if sys.platform.startswith("linux"):
            info = {line.split(":")[0]: int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()
                    if line.startswith(("MemTotal:", "MemAvailable:"))}
            if 0 <= info["MemAvailable"] <= info["MemTotal"] and info["MemTotal"] > 0:
                return info["MemAvailable"] < info["MemTotal"] / 10
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        pass
    return None


def budget(root):
    try:
        load = os.getloadavg()[0] / (os.cpu_count() or 1)
    except OSError:
        load = None
    signals = {"memory": memory_pressure(), "cpu": None if load is None else load >= 1.25,
               "disk": pressure(root)}
    return {"pressure": signals, "load_per_cpu": round(load, 2) if load is not None else None,
            "live_limit": live_limit(root),
            "scheduled_limit": min(2, live_limit(root)) if any(flag is not False for flag in signals.values())
            else live_limit(root)}


def incoming_batch(reg, maximum):
    """Recent dependency users signal a burst even before their first live request."""
    cutoff = time.time() - min(15, maximum)
    with reg.locked(read_only=True):
        return sum(1 for slot in reg.slots.values() if slot.get("lease") and not slot.get("borrowed")
                   and slot.get("needs") and slot["updated"] >= cutoff) >= 2


def idle_budget(maximum, launches, constrained, incoming=False):
    # A one-off launch gets a short window to establish repeated demand.
    window = maximum if launches >= 2 else max(1, maximum // 4)
    if constrained:
        return min(5, window)
    return max(window, min(15, maximum)) if incoming else window
