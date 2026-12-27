"""Opt-in, lazy npm setup for single-package projects with portable dependencies."""

import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import components
from discovery import Refused, changes, git, kind_of, profile
from policy import npm_context, record_use, shared_install
from registry import SETUP_FIELDS, reserve
from snapshots import directory_stamps, materialize

INSTALL = ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
HOOKS = {"preinstall", "install", "postinstall", "prepublish", "preprepare", "prepare",
         "postprepare", "dependencies"}


def setup_inputs(path):
    if any(kind_of(name) for name in changes(path)):
        raise Refused("commit setup inputs before using deps")
    return profile(path, "HEAD")


def validate_project(path, env):
    files = {"package.json", "package-lock.json"}
    if not files.issubset(env["inputs"]) or (path / "npm-shrinkwrap.json").exists():
        raise Refused("deps requires a committed root package.json and package-lock.json")
    if any((path / name).is_symlink() for name in (*files, ".npmrc")):
        raise Refused("linked npm inputs are not supported")
    if (path / ".npmrc").exists() and ".npmrc" not in env["inputs"]:
        raise Refused("uncommitted .npmrc; use run --prepare")
    entries = git(path, "ls-files", "-v", "-z", "--", *files, ".npmrc")
    if any(entry and not entry.startswith("H ") for entry in entries.split("\0")):
        raise Refused("hidden npm inputs require review")
    if git(path, "ls-files", "--", "node_modules"):
        raise Refused("node_modules contains tracked files")
    try:
        git(path, "check-ignore", "--no-index", "-q", "--", "node_modules/")
    except Refused as error:
        raise Refused("node_modules must be ignored by Git") from error

    package = json.loads((path / "package.json").read_text())
    lock = json.loads((path / "package-lock.json").read_text())
    packages = lock.get("packages", {}) if isinstance(lock, dict) else {}
    if (not isinstance(package, dict) or not isinstance(packages, dict) or "" not in packages
            or lock.get("lockfileVersion") not in (2, 3)):
        raise Refused("expected a valid npm v2/v3 lockfile with a packages map")
    if package.get("workspaces") or any(
        not isinstance(dep, dict) or dep.get("link") or
        str(dep.get("resolved", "")).startswith("file:") for dep in packages.values()
    ):
        raise Refused("workspaces or local dependencies require run --prepare")
    scripts = package.get("scripts", {})
    if (not isinstance(scripts, dict) or (path / "binding.gyp").exists() or HOOKS.intersection(scripts)
            or any(dep.get("hasInstallScript") for dep in packages.values())):
        raise Refused("install hooks require run --prepare; deps skips lifecycle scripts")


def compatibility_key(path, fingerprint):
    # Include the effective npm settings without storing config values in the registry.
    def query(*command):
        result = subprocess.run(command, cwd=path, capture_output=True, check=False)
        if result.returncode:
            raise Refused(f"cannot determine {command[0]} configuration")
        return json.loads(result.stdout)

    with ThreadPoolExecutor(max_workers=1) as pool:
        settings = pool.submit(query, "npm", "config", "list", "--json")
        node = query("node", "-p", "JSON.stringify([process.platform, process.arch, process.versions])")
        config = settings.result()
    if not config.get("npm-version") or any(config.get(flag) for flag in (
        "global", "dry-run", "package-lock-only", "workspace", "workspaces"
    )):
        raise Refused("unsupported npm configuration; use run --prepare")
    inputs = [fingerprint, INSTALL, node, config, os.getenv("NODE_ENV")]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def compatible(slot, modules, digest):
    return (modules.is_dir() and not modules.is_symlink() and slot.get("npm_key") == digest
            and slot.get("npm_inode") == modules.stat().st_ino)


def provision(home, slot, running, before, digest, share, before_install, *, quiet=False):
    """Caller holds an exclusive command lock and either a lease or a prewarm journal."""
    path = Path(slot["path"])
    modules = path / "node_modules"
    fingerprint = before["fingerprint"]
    if compatible(slot, modules, digest):
        result = {"action": "reused", "cloned": 0, "copied": 0}
    else:
        def verify():
            if setup_inputs(path)["fingerprint"] != fingerprint:
                raise Refused("setup inputs changed during deps; inspect the workspace")

        def install():
            verify()
            before_install()
            if os.path.lexists(modules):
                raise Refused("node_modules appeared during setup")
            # Keep the workspace locked if the supervising Python process is interrupted.
            process = subprocess.run([*INSTALL, "--prefix", path], cwd=path,
                                     stdout=subprocess.DEVNULL if quiet else sys.stderr,
                                     stderr=subprocess.DEVNULL if quiet else None,
                                     pass_fds=(running.fileno(),), check=False)
            if process.returncode:
                raise Refused("npm ci failed; no snapshot published")
            modules.mkdir(exist_ok=True)
            verify()
            if git(path, "branch", "--show-current") != (slot["branch"] or ""):
                raise Refused("checkout changed during installation; no snapshot published")

        result = materialize(home, path, digest, install, publish_on_miss=share)
        verify()
        slot.pop("prepared", None)
        stamp, reuse = directory_stamps(modules)
        slot.update(npm_key=digest, npm_inode=modules.stat().st_ino, npm_stamp=stamp, npm_reuse_stamp=reuse)
    slot.update(npm_context=npm_context(), npm_fingerprint=fingerprint)
    components.record(slot, before, "node")
    if set(before["detected"]) <= {"node", "toolchain"} and set(before["component_fingerprints"]) == {"node"}:
        slot["prepared"] = fingerprint
    if result["action"] == "installed":
        result["published"] = share
        result["reason"] = "shared demand" if share else "single workspace"
        if "unpublished" in result:
            result.update(published=False, warning="installed here, but the shared npm snapshot could not be saved: "
                                                   + result.pop("unpublished"))
    return result


def prepare(reg, lease, strategy="auto"):
    with reg.locked(read_only=True):
        key, slot = reg.find_lease(lease)
        if slot.get("borrowed"):
            raise Refused("deps only supports managed pool worktrees")
        path = Path(slot["path"])
        running = reserve(reg.command_lock(key))
        if not running:
            raise Refused("another command is running in this workspace", code="workspace_busy")

    with running:
        before = setup_inputs(path)
        validate_project(path, before)
        fingerprint = before["fingerprint"]
        digest = compatibility_key(path, fingerprint)
        share = strategy == "snapshot" or shared_install(reg, fingerprint)

        def before_install():
            with reg.locked():
                _, current = reg.find_lease(lease)
                reg.begin_setup(current, "node")

        result = provision(reg.home, slot, running, before, digest, share, before_install)
        if strategy == "snapshot" and result["action"] == "installed":
            result["reason"] = "explicit snapshot"
        # The command lock prevents lease transitions during verification. Don't
        # serialize four independent Git probes behind the registry writer lock.
        with reg.locked(read_only=True):
            reg.find_lease(lease)
        with reg.locked():
            # The host can attach or exit while npm runs. Merge setup into the
            # latest lease without rolling back a concurrent desktop handoff.
            _, current = reg.lookup(lease)
            for field in SETUP_FIELDS:
                if field in slot:
                    current[field] = slot[field]
                else:
                    current.pop(field, None)
            record_use(reg, current, result["action"])
            reg.save()
        return result
