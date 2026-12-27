"""Progressive provisioning: only explicit run commands can cross a resource boundary."""

import os
from pathlib import Path

import components
from discovery import Refused
from orchestration import budget

LEVELS = ("read", "edit", "test", "preview", "full")
LIVE = ("preview", "full")


def pressure_issues(resources):
    return [f"{name} pressure" if flag else f"{name} pressure unknown"
            for name, flag in resources["pressure"].items() if flag is not False]


def plan(level, workspace, evidence, resources, decision):
    """Report the most useful affordable step, without combining multiple slots."""
    states = evidence["components"]
    usable = sorted(key for key, state in states.items() if state == "matched")
    headroom = not pressure_issues(resources)
    prepare = []
    if level == "read" or decision == "blocked":
        next_step = "read"
    elif level == "edit" or decision == "ready":
        next_step = level
    else:
        next_step = "test" if usable else "edit"
        if headroom and decision != "review" and workspace["action"] in ("current", "reuse", "create"):
            prepare = sorted(key for key, state in states.items() if state == "missing")
    return {"requested": level, "recommended": next_step, "matched": usable,
            "prepare": prepare, "headroom": headroom}


def configure(args):
    """Validate opt-in guarded execution before touching the workspace."""
    if not args.level:
        if args.needs or args.isolated:
            raise Refused("--needs and --isolated require --level on run")
    elif args.prepare or args.patch or args.reuse_live:
        raise Refused("--level supports targeted preparation, tests or a new live command")
    elif args.level == "test":
        if args.live or args.services is not None or args.isolated:
            raise Refused("test level cannot request live resources")
        if args.prepare_part and (args.needs or args.release_on_success):
            raise Refused("use only --prepare-part for targeted setup")
    else:
        if args.prepare_part or (args.level == "full" and args.needs):
            raise Refused("prepare separately; full checks every recognized component")
        if args.isolated and not args.services:
            raise Refused("--isolated requires named services")
        if args.services is None or (args.services and not args.isolated):
            raise Refused("declare --services none or confirm application routing with --services LIST --isolated")
        args.live = True
    args.services = args.services or ()


def guard(args, slot, profile, env):
    """Called with the command lock held. Return a receipt to skip redundant setup."""
    if slot.get("borrowed"):
        raise Refused("guarded provisioning requires a managed workspace")
    roots = components.roots(profile)
    if args.prepare_part:
        keys = [args.prepare_part]
    elif args.level == "full":
        keys = sorted(roots)
    else:
        keys = args.needs or slot.get("needs") or sorted(roots)
    if not set(keys) <= profile["component_fingerprints"].keys():
        raise Refused("requested component has no recognized setup inputs")
    if not keys and profile["detected"]:
        raise Refused("unsupported dependency roots; review project setup")
    evidence = components.evidence(slot, profile, components.contexts(env), keys)
    for key in set(keys).intersection(evidence["matching_components"]):
        mark = slot["components"][key]
        if "sync_tree" in mark:
            from discovery import digest
            from sync_backup import stamp
            from sync_managers import inputs, tool_evidence

            current = stamp(Path(slot["path"]), key, {"tree": mark["sync_tree"]})
            if not current or current["tree"] != mark["sync_tree"]:
                raise Refused("dependencies changed after sync; review before testing")
            name, summary = inputs(Path(slot["path"]), key)
            if (name != mark["sync_manager"] or mark["sync_tools"] not in (tool_evidence(name, env), tool_evidence(name, env, device=True))
                    or digest(summary["sync_sources"]) != mark["sync_sources"]):
                raise Refused("setup changed; sync again before testing")
    if args.prepare_part:
        part = args.prepare_part
        if evidence["components"][part] == "matched":
            return {"action": "reused", "component": part}
        target = components.dependency_path(Path(slot["path"]), part)
        if evidence["components"][part] != "missing" or os.path.lexists(target):
            raise Refused("existing or stale setup requires review; command not run")
    else:
        missing = sorted(set(keys) - set(evidence["matching_components"]))
        if missing:
            raise Refused("verify required components first: " + ", ".join(missing), code="setup_needed")
    if args.prepare_part or args.level in LIVE:
        issues = pressure_issues(budget(Path(slot["path"])))
        if issues:
            raise Refused("provisioning deferred: " + ", ".join(issues))
    return None
