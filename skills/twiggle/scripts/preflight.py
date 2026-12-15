"""Advisory, local checks. No reservation, project command, Docker query or cache publication."""

import re
import shutil
from pathlib import Path

import components
import processes
import selection
from discovery import Refused, changes, kind_of
from orchestration import LIVE_LIMIT, budget, classify
from runtime import queue


def services(text):
    names = set(text.split(","))
    if not names <= {"postgres", "redis", "queue"}:
        raise Refused("expected a comma-separated list of postgres, redis or queue")
    return names


def requirements(args):
    """Service names are declarations or hints, never evidence of application isolation."""
    words = set(re.findall(r"[a-z0-9]+", args.task.lower()))
    shared = services(args.shared) if args.shared is not None else set()
    if args.services == "none":
        if shared:
            raise Refused("--services none conflicts with --shared")
        required = set()
    elif args.services is not None:
        required = services(args.services)
    else:
        required = words & {"postgres", "redis", "queue"}
        if "postgresql" in words:
            required.add("postgres")
    live = bool(args.live or args.services is not None or shared or words & {"preview", "live"})
    states = {name: "shared" if name in shared else "unsupported" if name == "queue" else "unverified"
              for name in sorted(required | shared)}
    if live and not states and args.services is None:
        states["application"] = "unverified"
    return live, states if live else {}


def predict(reg, summary, cold, fresh, needs, reusable):
    # The slow Git/listener checks run on our snapshot, outside the registry lock.
    # Do not join the writer scan: its rendezvous creates a temporary file.
    skipped = {}
    scan = None
    failed = False
    if not fresh:
        for key, slot in reg.slots.items():
            if slot.get("lease") or slot.get("borrowed") or slot.get("pending"):
                continue
            try:
                path = reusable(reg, key, slot, cold)
            except (Refused, OSError):
                skipped[key] = "checkout needs review"
                continue
            if scan is None:
                try:
                    scan = processes.listeners() if shutil.which("lsof") else False
                except (Refused, ValueError):
                    scan = False
                    failed = True
            if failed:
                skipped[key] = "listener scan failed"
            elif scan and processes.blocked(path, *scan):
                skipped[key] = "active listener"
    choice = selection.pick(reg.slots, summary, skipped, cold=cold, fresh=fresh, needs=needs)
    choice["skipped"] = skipped
    return choice, scan is False


def setup(slot, summary, needs, cold):
    matches = components.report(slot, summary)
    keys = summary["component_fingerprints"]
    if not needs and not cold:
        # Show real nested roots, not also their synthetic repository-wide keys.
        nested = {k.split(":")[0] for k in keys if ":" in k}
        roots = {kind_of(path) for path in summary["inputs"] if "/" not in path}
        needs = sorted(k for k in keys if k not in nested or k in roots)
    states = {}
    for key in needs:
        if key in matches["matching_components"]:
            state = "matched"
        elif matches["python_checks"].get(key, {}).get("status") == "review":
            state = "unverified"
        elif key in slot.get("components", {}):
            state = "stale"
        elif matches["preparation_matches"] or (slot and components.identity(Path(slot["path"]), key)):
            state = "unverified"
        else:
            state = "missing"
        states[key] = state
    return {"components": states, "preparation_matches": matches["preparation_matches"],
            "python_checks": matches["python_checks"], "invalidated": matches["invalidated"],
            "setup_required": [k for k, state in states.items() if state in ("missing", "stale")]}


def advise(workspace, dependencies, resources, live, isolation, issues):
    if workspace["action"] == "blocked":
        return "blocked", "Pool full. Review existing reservations and unavailable slots."
    if live:
        for name, flag in resources["pressure"].items():
            if flag is not False:
                issues.append(f"{name} pressure" if flag else f"{name} pressure unknown")
        if resources["live"] >= resources["scheduled_limit"] or resources["queued"]:
            issues.append("live capacity occupied or queued")
        issues.extend(f"{name} isolation {state}" for name, state in isolation.items())
        if dependencies["setup_required"]:
            issues.append("dependency setup required")
    if "unverified" in dependencies["components"].values():
        issues.append("verify dependencies before considering a reinstall")
    if live and issues:
        return "defer_live", "Defer live preview. Prefer a targeted check with verified local dependencies."
    if issues:
        return "review", "Resolve the reported checks before proceeding."
    if dependencies["setup_required"]:
        return "setup_required", "Review missing or stale setup before installing anything."
    return "ready", "Recheck the reservation and required artifacts before running the task."


def preferences(args, summary, live, slot=None):
    cold, needs = args.cold, args.needs or []
    if not cold and not needs:
        if slot is not None and not args.task:
            cold, needs = slot.get("cold", False) and not live, slot.get("needs", [])
        else:
            plan = classify(args.task, summary)
            cold, needs = plan["cold"], plan["needs"]
    if not set(needs) <= summary["component_fingerprints"].keys():
        raise Refused("requested component has no recognized setup inputs at the selected base")
    return cold, needs


def report(reg, args, reusable):
    live, isolation = requirements(args)
    resources = budget(reg.root)
    issues = []
    with reg.locked(read_only=True):
        resources["live"] = sum(reg.held(reg.home / f"live-{n}.lock") for n in range(1, LIVE_LIMIT + 1))
        resources["queued"] = len(queue(reg))
        if args.lease is not None:
            key, slot = reg.find_lease(args.lease)
            workspace = {"action": "current", "id": key}
            revision = reg.trees[slot["path"]]["HEAD"]
            if reg.busy(key):
                issues.append("workspace command already running")
            edits = [p for p in changes(slot["path"]) if kind_of(p)]
            if edits:
                issues.append("uncommitted setup inputs")
            summary = dict(reg.committed(revision), modified_inputs=edits)
            cold, needs = preferences(args, summary, live, slot)
            dependencies = setup(slot, summary, needs, cold)

    if args.lease is None:
        summary = dict(reg.committed(reg.resolved), modified_inputs=[])
        cold, needs = preferences(args, summary, live)
        workspace, unknown = predict(reg, summary, cold, args.fresh, needs, reusable)
        if unknown:
            issues.append("listener scan unavailable")
        dependencies = setup(reg.slots.get(workspace["id"], {}), summary, needs, cold)
    if not cold and not dependencies["components"] and summary["detected"]:
        issues.append("no supported dependency roots; review project setup")
    decision, recommendation = advise(workspace, dependencies, resources, live, isolation, issues)
    return {"decision": decision, "recommendation": recommendation, "issues": issues,
            "workspace": workspace, "live": live, "services": isolation, "resources": resources,
            "cold": cold, "needs": needs, **dependencies}


def display(result, explain=False):
    workspace = result["workspace"]
    resources = result["resources"]
    print("Twiggle · Environment preflight")
    decision = workspace["action"] + (" " + workspace["id"] if workspace["id"] else "")
    if workspace.get("reason"):
        decision += " · " + workspace["reason"]
    print("Workspace       " + decision)
    if explain:
        for key, row in workspace.get("candidates", {}).items():
            details = [row["reason"]]
            if row.get("matching_components"):
                details.append("matches " + ", ".join(row["matching_components"]))
            details.extend(f"{part}: {why}" for part, why in row.get("invalidated", {}).items())
            print(f"  {key}  " + "; ".join(details))
    for key, state in result["components"].items():
        print(f"{key:<15} {state}")
        if key in result["python_checks"]:
            check = result["python_checks"][key]
            print("  " + "; ".join([check["status"], *check.get("changes", [])]))
    if result["preparation_matches"]:
        print("Project setup   recorded match")
    for name, state in result["services"].items():
        print(f"{name:<16}isolation {state}")
    flags = {True: "pressure", False: "normal", None: "unknown"}
    print("Resources       " + ", ".join(f"{k} {flags[v]}" for k, v in resources["pressure"].items()))
    print(f"Live permits    {resources['live']}/{resources['scheduled_limit']} scheduled, {resources['queued']} queued")
    for reason in result["issues"]:
        if reason not in (f"{name} isolation {state}" for name, state in result["services"].items()):
            print(f"  - {reason}")
    print("Decision        " + result["decision"].replace("_", " ").upper())
    print(result["recommendation"])
