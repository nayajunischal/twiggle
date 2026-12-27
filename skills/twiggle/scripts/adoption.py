"""Explicit, lease-bound verification of Python records predating environment stamps."""

import json
import subprocess
import sys
from pathlib import Path

import alignment
import components
import python_env
from discovery import Refused, changes, profile
from registry import reserve

PROBE = """\
import json, os, sys, sysconfig
info = os.stat(sysconfig.get_path("purelib"))
print(json.dumps([os.path.realpath(sys.prefix), sys.prefix != sys.base_prefix, info.st_ino]))
"""


def baseline(slot, part, env):
    old = slot.get("components", {}).get(part)
    if not old or "tree" in old:
        raise Refused("adoption requires an existing legacy Python record (one without a contents stamp)")
    root = Path(slot["path"])
    current = profile(root, "HEAD")
    current["modified_inputs"] = changes(root)
    if (current["component_fingerprints"].get(part) != old["fingerprint"]
            or components.modified(current, part)):
        raise Refused("Python setup inputs changed; cannot adopt")
    identity = components.identity(root, part, old["directory"])
    if not identity or identity != old["directory"]:
        raise Refused("recorded Python directory missing or replaced")
    directory = components.dependency_path(root, part)
    stamp = python_env.snapshot(directory)
    if not stamp or not stamp["isolated"]:
        raise Refused("adoption requires an intact isolated Python environment")
    if "venv" in old and old["venv"] != python_env.snapshot(directory, old["venv"]):
        raise Refused("recorded Python directory missing or replaced")
    exact, groups = python_env.context(env)
    if not groups["python3"] or "unreadable" in groups.values():
        raise Refused("cannot verify Python tool identity")
    try:
        tree = python_env.tree_stamp(directory)
    except OSError as error:
        raise Refused("cannot record the Python environment's contents") from error
    # Compared again after verification: a check that changes the environment is refused.
    return directory, dict(old, context=exact, python_context=groups, venv=stamp, tree=tree)


def adopt(reg, args):
    part, command = args.part, args.command
    if part.partition(":")[0] != "python":
        raise Refused("only legacy Python environments can be adopted")
    if not command or set(command) & {"-h", "--help", "--version", "--collect-only", "--co", "--fixtures"}:
        raise Refused("supply a trusted Python check after --")
    with reg.locked(read_only=True):
        key, slot = reg.find_lease(args.lease)
        if slot.get("borrowed"):
            raise Refused("adoption requires a managed workspace")
        _, env = alignment.snapshot(reg)
        head = reg.trees[slot["path"]]["HEAD"]
        running = reserve(reg.command_lock(key))
        if not running:
            raise Refused("another command is running in this workspace", code="workspace_busy")

    with running:
        root = Path(slot["path"])
        if command[:2] not in (["-m", "pytest"], ["-m", "unittest"]):
            script = root / command[0]
            if (command[0].startswith("-") or script.suffix != ".py" or not script.is_file()
                    or script.resolve() != script or not script.is_relative_to(root)):
                raise Refused("use a checkout Python verification script, -m pytest or -m unittest")
        directory, mark = baseline(slot, part, env)
        python = directory / "bin/python"
        env["PWD"] = str(root)
        for name in ("TWIGGLE_POSTGRES_URL", "TWIGGLE_REDIS_URL"):
            env.pop(name, None)
        options = {"cwd": root, "env": env, "pass_fds": (running.fileno(),)}
        try:
            probe = subprocess.run([python, "-IB", "-c", PROBE], **options, check=False, capture_output=True, timeout=15)
        except subprocess.TimeoutExpired as error:
            raise Refused("Python interpreter verification timed out") from error
        expected = [str(directory), True, mark["venv"]["site-packages"][1]]
        if probe.returncode or probe.stdout.strip() != json.dumps(expected).encode():
            raise Refused("Python interpreter did not confirm the recorded environment")
        # The caller supplies the project-specific verification. Never run an installer.
        result = subprocess.run([python, "-EBs", *command], **options, check=False, stdout=sys.stderr)
        if result.returncode:
            raise Refused("Python verification failed; legacy record retained")
        with reg.locked():
            current_key, current = reg.find_lease(args.lease)
            if (current_key != key or current["path"] != slot["path"] or reg.trees[slot["path"]]["HEAD"] != head
                    or current.get("components", {}).get(part) != slot["components"][part]
                    or baseline(current, part, env) != (directory, mark)):
                raise Refused("workspace or Python environment changed during verification; adoption refused")
            current["components"][part] = mark
            reg.save()
    return {"action": "adopted", "id": key, "component": part}
