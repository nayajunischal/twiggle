"""Advisory, local checks. No reservation, project command, Docker query or cache publication."""

import re
from pathlib import Path

import alignment
import components
import processes
import provisioning
import selection
from discovery import Refused, changes, kind_of
from orchestration import budget, classify
from policy import LIVE_MAX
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
    level = getattr(args, "level", None)
    isolated = getattr(args, "isolated", False)
    routed = getattr(args, "routes", None) is not None
    if isolated and (not args.services or args.services == "none" or shared or ("queue" in required and not routed)):
        raise Refused("--isolated requires explicit supported services without shared endpoints")
    live = bool(args.live or args.services is not None or shared or level in provisioning.LIVE
                or (not level and words & {"preview", "live"}))
    if level and level not in provisioning.LIVE and live:
        raise Refused("only preview and full levels accept live options")
    if level in ("read", "edit") and (args.needs or args.fresh or args.lease and level == "read"):
        raise Refused("read and edit levels do not select dependency roots or fresh slots; read needs no lease")
    if (level in ("test", "preview", "full") and args.cold) or (level == "full" and args.needs):
        raise Refused("guarded checks require dependency evidence; full checks every recognized component")
    states = {name: "shared" if name in shared else "unsupported" if name == "queue" else "unverified"
              for name in sorted(required | shared)}
    if routed and "queue" in required and "queue" not in shared:
        states["queue"] = "unverified"
    if live and not states and args.services is None:
        states["application"] = "unverified"
    if isolated:
        states = dict.fromkeys(sorted(required), "declared_isolated")
    return live, states if live else {}


def predict(reg, summary, cold, fresh, needs, reusable, env):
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
            except components.Altered as error:
                # As `work` would record it, but only in this snapshot.
                reg.slots[key] = components.without(slot, error.parts)
                path = Path(slot["path"])
            except (Refused, OSError):
                skipped[key] = "checkout needs review"
                continue
            if scan is None:
                try:
                    scan = processes.listeners() if processes.scanner() else False
                except (Refused, ValueError):
                    scan = False
                    failed = True
            if failed:
                skipped[key] = "listener scan failed"
            elif scan and processes.blocked(path, *scan):
                skipped[key] = "active listener"
    choice = selection.pick(reg, summary, skipped, env=env, cold=cold, fresh=fresh, needs=needs)
    for key in choice.get("reclaim", ()):
        skipped.pop(key, None)
    choice["skipped"] = skipped
    return choice, scan is False


def predict_sync(reg, slot, part, manager, profile, incremental):
    """Prediction only. No toolchain, snapshot or private journal access."""
    path = components.dependency_path(Path(slot["path"]), part)
    mark = slot.get("components", {}).get(part, {})
    if not path.exists():
        if manager == "npm":
            # Only a hint. Execution recomputes the effective settings and
            # checks the snapshot again while holding its shared lock.
            import private_state
            from sync_verify import read

            clone = private_state.clone_id(reg.home.parent)
            marker = Path("npm-snapshots") / clone / "npm-snapshot" / f"{clone}-key"
            try:
                key = read(private_state.state_home(), marker, 128).decode()
            except FileNotFoundError:
                key = None
            if key and any(s.get("npm_key") == key and s.get("npm_fingerprint") == profile["fingerprint"]
                           for s in reg.slots.values()):
                return "restore", "matching snapshot recorded; npm settings still need verification"
            return "clean", "empty target; check for an exact npm snapshot during setup"
        return "clean", "empty target"
    if mark.get("sync_manager") != manager and not (manager == "npm" and slot.get("npm_key")):
        return "review", "existing installation lacks sync provenance"
    if mark.get("fingerprint") == profile["component_fingerprints"][part]:
        return "reuse", "recorded inputs match; integrity checks still required"
    return ("refresh" if incremental and manager != "npm" else "clean"), "committed dependency inputs changed"


def setup(slot, summary, needs, cold, env, ranked=None):
    keys = [] if cold else needs or sorted(components.roots(summary))
    if cold:
        result = components.evidence({}, summary, None, [])
    elif ranked:
        # Use the same snapshot for the selected row and the recommendation.
        result = {field: ranked[field] for field in
                  ("matching_components", "invalidated", "python_checks", "preparation_matches")}
        result["components"] = {key: ranked["components"][key] for key in keys}
    else:
        context = components.contexts(env) if slot.get("components") else None
        result = components.evidence(slot, summary, context, keys)
    states = result["components"]
    result["setup_required"] = [k for k, state in states.items() if state in ("missing", "stale")]
    result["review_required"] = [k for k, state in states.items() if state in ("unrecorded", "revalidation_required")]
    return result


def advise(workspace, dependencies, resources, live, isolation, issues):
    if workspace["action"] == "blocked":
        return "blocked", "Pool full. Review existing reservations and unavailable slots."
    if live:
        issues.extend(provisioning.pressure_issues(resources))
        if resources["live"] >= resources["scheduled_limit"] or resources["queued"]:
            issues.append("live capacity occupied or queued")
        issues.extend(f"{name} isolation {state}" for name, state in isolation.items() if state != "declared_isolated")
        if dependencies["setup_required"]:
            issues.append("dependency setup required")
    if "unrecorded" in dependencies["components"].values():
        issues.append("verify unrecorded dependencies")
    if "revalidation_required" in dependencies["components"].values():
        issues.append("revalidate existing dependencies before considering a reinstall")
    if live and issues:
        return "defer_live", "Defer live preview. Prefer a targeted check with verified local dependencies."
    if issues:
        return "review", "Resolve the reported checks before proceeding."
    if dependencies["setup_required"]:
        return "setup_required", "Review missing or stale setup before installing anything."
    return "ready", "Recheck the reservation and required artifacts before running the task."


def preferences(args, summary, live, slot=None):
    level = getattr(args, "level", None)
    if level in ("read", "edit"):
        return True, []
    if level == "full":
        return False, sorted(components.roots(summary))
    cold, needs = args.cold, args.needs or []
    if not cold and not needs:
        if slot is not None and (not args.task or level in ("test", "preview")):
            cold, needs = slot.get("cold", False) and not live, slot.get("needs", [])
        else:
            plan = classify(args.task, summary)
            cold, needs = plan["cold"], plan["needs"]
    if level in ("test", "preview"):
        cold = False
        needs = needs or sorted(components.roots(summary))
    if not set(needs) <= summary["component_fingerprints"].keys():
        raise Refused("requested component has no recognized setup inputs at the selected base")
    return cold, needs


def report(reg, args, reusable):
    live, isolation = requirements(args)
    level = getattr(args, "level", None)
    routing_plan = {}
    if getattr(args, "routes", None) is not None:
        import routing

        requested = services(args.services) if args.services not in ("none", None) else set()
        mapping = routing.validate(reg, args, requested)
        routing_plan["routing"] = {"roles": sorted(set(mapping.values())), "verification": "required_at_launch"}
    resources = budget(reg.root)
    issues = []
    with reg.locked(read_only=True):
        unset, env = alignment.snapshot(reg)
        resources["live"] = sum(reg.held(reg.home / f"live-{n}.lock") for n in range(1, LIVE_MAX + 1))
        resources["queued"] = len(queue(reg))
        if args.lease is not None:
            key, slot = reg.find_lease(args.lease)
            workspace = {"action": "current", "id": key}
            revision = reg.trees[slot["path"]]["HEAD"]
            if slot.get("borrowed") and level in ("test", "preview", "full"):
                issues.append("guarded provisioning requires a managed workspace")
            if reg.busy(key):
                issues.append("workspace command already running")
            edits = [p for p in changes(slot["path"]) if kind_of(p)]
            if edits:
                issues.append("uncommitted setup inputs")
            summary = dict(reg.committed(revision), modified_inputs=edits)
            cold, needs = preferences(args, summary, live, slot)
            dependencies = setup(slot, summary, needs, cold, env)

    if args.lease is None:
        summary = dict(reg.committed(reg.resolved), modified_inputs=[])
        cold, needs = preferences(args, summary, live)
        if level == "read":
            workspace, unknown = {"action": "none", "id": None, "candidates": {}}, False
        else:
            workspace, unknown = predict(reg, summary, cold, args.fresh, needs, reusable, env)
        if unknown:
            issues.append("listener scan unavailable")
        dependencies = setup({}, summary, needs, cold, env, workspace["candidates"].get(workspace["id"]))
    if not cold and not dependencies["components"] and summary["detected"]:
        issues.append("no supported dependency roots; review project setup")
    decision, recommendation = advise(workspace, dependencies, resources, live, isolation, issues)
    if level == "test" and decision == "setup_required" and provisioning.pressure_issues(resources):
        issues.extend(provisioning.pressure_issues(resources))
        decision = "defer_setup"
    level = level or ("preview" if live else "edit" if cold else "test")
    plan = provisioning.plan(level, workspace, dependencies, resources, decision)
    if level == "read":
        recommendation = "Read in place. No reservation or setup needed."
    elif level == "test" and decision in ("defer_setup", "setup_required") and not plan["headroom"]:
        recommendation = "Defer new setup under pressure. Use only existing verified components."
    return {"decision": decision, "recommendation": recommendation, "issues": issues,
            "provisioning": plan, "python_alignment": unset, **routing_plan,
            "workspace": workspace, "live": live, "services": isolation, "resources": resources,
            "cold": cold, "needs": needs, **dependencies}


def component_label(result, key):
    state = result["components"][key].replace("_", " ")
    reason = result["invalidated"].get(key)
    check = result["python_checks"].get(key)
    label = f"{state} ({reason})" if reason else state
    if check:
        if not reason:
            label += " · " + check["status"].replace("_", " ")
        if check.get("changes"):
            label += ": " + ", ".join(check["changes"])
        if check.get("reason"):
            label += "; " + check["reason"]
    return label


def display(result, explain=False):
    workspace = result["workspace"]
    resources = result["resources"]
    print("Twiggle · Environment preflight")
    plan = result["provisioning"]
    print(f"Level           {plan['requested']} · recommended: {plan['recommended']}")
    if result["python_alignment"]:
        print("Python unset    " + ", ".join(result["python_alignment"]))
    decision = workspace["action"] + (" " + workspace["id"] if workspace["id"] else "")
    if workspace.get("reason"):
        decision += " · " + workspace["reason"]
    print("Workspace       " + decision)
    candidates = workspace.get("candidates", {}) if explain else {}
    if workspace["id"] not in candidates:
        for key in result["components"]:
            print(f"{key:<15} {component_label(result, key)}")
        if result["preparation_matches"]:
            print("Project record  matches (does not verify individual dependencies)")
    if candidates:
        for key in sorted(candidates, key=lambda k: k != workspace["id"]):
            row = candidates[key]
            print(f"  {key}  {row['reason']}")
            if row.get("preparation_matches"):
                print("    Project record  matches (check components separately)")
            for part in row.get("components", {}):
                print(f"    {part:<15} {component_label(row, part)}")
    if workspace.get("unavailable_components"):
        print("No eligible match for " + ", ".join(workspace["unavailable_components"]))
    elsewhere = set(workspace.get("unmatched_components", [])) - set(workspace.get("unavailable_components", []))
    if elsewhere:
        print("Matched only in other slots: " + ", ".join(sorted(elsewhere)))
    for name, state in result["services"].items():
        print(f"{name:<16}isolation {state}")
    if "routing" in result:
        print("Mapped roles    " + ", ".join(result["routing"]["roles"]))
        print("Routing         Effective settings check required at launch")
    flags = {True: "pressure", False: "normal", None: "unknown"}
    print("Resources       " + ", ".join(f"{k} {flags[v]}" for k, v in resources["pressure"].items()))
    print(f"Live permits    {resources['live']}/{resources['scheduled_limit']} scheduled, {resources['queued']} queued")
    for reason in result["issues"]:
        if reason not in (f"{name} isolation {state}" for name, state in result["services"].items()):
            print(f"  - {reason}")
    print("Decision        " + result["decision"].replace("_", " ").upper())
    print(result["recommendation"])
