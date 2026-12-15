"""Read-only Git inventory and environment hints. Never execute project scripts here."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path


class Refused(Exception):
    """An operation cannot proceed without risking another task's state."""


@lru_cache(maxsize=1)
def git_program():
    # Apple's /usr/bin/git is a launcher. Resolve the selected toolchain once,
    # while respecting custom Git binaries on PATH and DEVELOPER_DIR.
    if sys.platform == "darwin" and shutil.which("git") == "/usr/bin/git":
        result = subprocess.run(["/usr/bin/xcrun", "--find", "git"], capture_output=True, check=False)
        if not result.returncode:
            return os.fsdecode(result.stdout).strip()
    return "git"


def git(root, *args):
    command = [git_program(), "--no-optional-locks", "-C", str(root), *args]
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode:
        raise Refused(os.fsdecode(result.stderr).strip() or f"git {args[0]} failed")
    return os.fsdecode(result.stdout).removesuffix("\n")


def worktrees(root):
    """Use -z throughout: Git paths can contain spaces, quotes and newlines."""
    result = {}
    for block in git(root, "worktree", "list", "--porcelain", "-z").split("\0\0"):
        if not block:
            continue
        info = {}
        for field in block.split("\0"):
            key, _, value = field.partition(" ")
            info[key] = value or True
        result[info["worktree"]] = info
    return result


MANIFESTS = {
    "node": ("package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock",
             "pnpm-lock.yaml", "pnpm-workspace.yaml", "bun.lock", "bun.lockb",
             ".npmrc", ".yarnrc.yml", ".node-version", ".nvmrc"),
    "python": ("pyproject.toml", "setup.py", "setup.cfg", "uv.lock", "poetry.lock",
               "Pipfile", "Pipfile.lock", ".python-version"),
    "go": ("go.mod", "go.sum", "go.work", "go.work.sum"),
    "rust": ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml"),
    "ruby": ("Gemfile", "Gemfile.lock", ".ruby-version"),
    "java": ("pom.xml", "build.gradle", "build.gradle.kts", "gradle.lockfile"),
    "php": ("composer.json", "composer.lock"),
    "toolchain": (".tool-versions", "mise.toml", ".mise.toml"),
}
KIND = {name: kind for kind, files in MANIFESTS.items() for name in files}
COMPONENTS = {"node": "node_modules", "python": ".venv"}


def kind_of(path):
    name = path.rsplit("/", 1)[-1]
    if name.startswith("requirements") and name.endswith((".txt", ".in")):
        return "python"
    if name.startswith(("compose.", "docker-compose.")) and name.endswith((".yaml", ".yml")):
        return "compose"
    if name == "Dockerfile" or name.startswith("Dockerfile."):
        return "docker"
    return KIND.get(name)


def profile(root, revision):
    """Use committed blob IDs so even a cold checkout can be matched before creation."""
    inputs = {}
    for entry in git(root, "ls-tree", "-rz", "--full-tree", revision).split("\0"):
        if entry:
            meta, path = entry.split("\t", 1)
            if kind_of(path):
                inputs[path] = meta
    fingerprint = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    detected = {kind_of(path) for path in inputs}
    components = {}
    for kind in COMPONENTS.keys() & detected:
        subset = {name: meta for name, meta in inputs.items() if kind_of(name) in (kind, "toolchain")}
        components[kind] = hashlib.sha256(json.dumps(subset, sort_keys=True).encode()).hexdigest()
    return {
        "fingerprint": fingerprint,
        "component_fingerprints": components,
        "inputs": sorted(inputs),
        "detected": sorted(detected),
    }


def describe(root, summary):
    """Only expose script names, never commands, credentials or environment values."""
    scripts = {}
    for path in summary["inputs"]:
        if path.rsplit("/", 1)[-1] != "package.json":
            continue
        try:
            package = json.loads(git(root, "show", f"HEAD:{path}"))
            commands = package.get("scripts", {})
            scripts[path] = sorted(name for name in commands if name.split(":")[0] in
                                   {"lint", "test", "typecheck", "check", "dev", "build", "start"})
        except (ValueError, AttributeError, TypeError, Refused):
            scripts[path] = []
    return {**summary, "scripts": scripts}


OPERATIONS = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD",
              "REVERT_HEAD", "BISECT_START", "sequencer", "index.lock")
CACHES = {"node_modules", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache",
          ".mypy_cache", ".next", ".turbo"}


def changes(path):
    # -z and --no-renames give exactly one path per record.
    raw = git(path, "status", "--porcelain=v1", "-z", "--no-renames",
              "--untracked-files=all", "--ignore-submodules=none")
    return [item[3:] for item in raw.split("\0") if item]


def verify_switch(path, head, branch=None):
    """Verify the checked-out commit, branch and cleanliness in one Git invocation."""
    rows = git(path, "status", "--porcelain=v2", "--branch", "--no-ahead-behind", "-z",
               "--untracked-files=normal", "--ignore-submodules=none").split("\0")
    headers = {row for row in rows if row.startswith("# ")}
    if (f"# branch.oid {head}" not in headers or
            f"# branch.head {branch or '(detached)'}" not in headers or
            any(row and row not in headers for row in rows)):
        raise Refused("unexpected checkout state after branch switch; inspect before reuse")


def validate_checkout(path, info, *, pooled, removing=False, verified_gitdir=None, managed_npm=False):
    """Check before a branch switch or removal. Ignore only known cache directories."""
    if not info or "prunable" in info or "locked" in info or "bare" in info:
        raise Refused("worktree missing, locked, bare or prunable")
    # Registered slots were just verified by Registry.identify under the same lock.
    if verified_gitdir is None:
        if path.resolve() != path or git(path, "rev-parse", "--show-toplevel") != str(path):
            raise Refused("checkout path changed")
        verified_gitdir = git(path, "rev-parse", "--absolute-git-dir")
    gitdir = Path(verified_gitdir)
    if any((gitdir / name).exists() for name in OPERATIONS):
        raise Refused("Git operation in progress")
    ignored = ["--ignored=matching"] if pooled else []
    records = git(path, "status", "--porcelain=v1", "-z", "--no-renames",
                  "--untracked-files=normal", "--ignore-submodules=none", *ignored).split("\0")
    if any(row and not row.startswith("!! ") for row in records):
        raise Refused("tracked or untracked changes; preserve the work before switching")
    if any(row and row[0] != "H" for row in git(path, "ls-files", "-v", "-z").split("\0")):
        raise Refused("hidden index changes or sparse checkout; needs review")
    if pooled:
        for record in records:
            if record.startswith("!! "):
                relative = Path(record[3:])
                if (removing and not (managed_npm and relative == Path("node_modules"))
                        or not any(part in CACHES for part in relative.parts)):
                    raise Refused("ignored files need review before reuse or removal")
                if (path / relative).is_symlink():
                    raise Refused("linked cache needs review")
    return gitdir
