"""Explicit, script-free setup policies for single-root dependency sync."""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

import npm_deps
import python_env
import sync_verify
from discovery import (
    Refused,
    affects,
    changes,
    digest,
    git,
    git_bytes,
    profile,
    scope_of,
)
from sync_verify import read, require

LOCKS = {"node": {"pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "package-lock.json": "npm",
                  "bun.lockb": None, "bun.lock": None, "npm-shrinkwrap.json": None},
         "python": {"uv.lock": "uv", "poetry.lock": "poetry", "Pipfile.lock": None}}
MANIFEST = {"node": "package.json", "python": "pyproject.toml"}
INSTALL = {
    "pnpm": ("install", "--frozen-lockfile", "--ignore-scripts", "--ignore-pnpmfile",
             "--package-import-method=copy", "--config.modules-cache-max-age=0", "--config.hoist=false"),
    "yarn": ("install", "--immutable", "--mode=skip-build"),
    "uv": ("sync", "--locked", "--no-build", "--no-install-project", "--link-mode=copy"),
    "poetry": ("sync", "--no-root", "--no-ansi"),
    "npm": tuple(npm_deps.INSTALL[1:]),
}
# In particular, uv's JSON graph is experimental and can change between patches.
VERSIONS = {"pnpm": "10.27.0", "uv": "0.14.0", "yarn": "4.17.1", "poetry": "2.4.3"}
OFFLINE_UV = "0.12.15"


class Failed(Refused):
    """Manager failed; never automatically rerun an install after this."""


def tool_evidence(name, env, device=False):
    """Cheap guarded-run check: tools and manager-specific settings, without
    running them. `device` gives the form that older records have."""
    # The caller and the manager can have different working directories.
    # Empty entries also resolve relative to the child process's directory.
    require(all(os.path.isabs(path) for path in os.get_exec_path(env)),
            "sync requires absolute PATH entries; review tool selection")
    node = name in ("pnpm", "npm", "yarn")
    prefixes = ("NPM_CONFIG_", "NODE_", "PNPM_", "YARN_", "COREPACK_") if node else ("UV_", "POETRY_")
    settings = {key: value for key, value in env.items() if key.upper().startswith(prefixes)}
    for tool in (name, "node" if node else "python3"):
        location = shutil.which(tool, path=env.get("PATH"))
        require(location and os.path.isabs(location), f"{tool} is unavailable on an absolute path")
        settings[tool] = python_env.executable(Path(location), device)
    return digest(settings)


def node_sources(manifest):
    """Only support registry packages and committed local tarballs, never linked projects."""
    for group in ("dependencies", "devDependencies"):
        for spec in manifest.get(group, {}).values():
            if spec.startswith("file:"):
                path = spec[5:]
                require(re.fullmatch(r"(?:[\w-]+/)*[\w.-]+\.tgz", path), "expected a project-local tarball")
                yield path
            else:
                require(":" not in spec and "/" not in spec, "custom dependency sources require review")


def archives(root, paths):
    if not paths:
        return {}
    require(len(paths) <= 512 and sum(map(len, paths)) < 64000, "too many local dependencies")
    rows = git(root, "ls-tree", "-z", "HEAD", "--", *sorted(paths))
    ids = {}
    for row in filter(None, rows.split("\0")):
        header, name = row.split("\t", 1)
        mode, kind, oid = header.split()
        require(mode.startswith("100") and kind == "blob" and name in paths, "unexpected dependency source")
        data = read(root, name, 32 << 20)
        blob = f"blob {len(data)}\0".encode() + data
        require(hashlib.new("sha1" if len(oid) == 40 else "sha256", blob).hexdigest() == oid,
                "local dependency differs from HEAD")
        ids[name] = oid
    require(set(ids) == paths, "local dependencies must be committed")
    return ids


def inputs(root, part):
    summary = profile(root, "HEAD")
    names = [p for p in summary["inputs"] if affects(part, p)]
    locks = [k for k in LOCKS[part] if k in names or os.path.lexists(root / k)]
    require(len(locks) == 1 and LOCKS[part][locks[0]] and locks[0] in names,
            "expected one supported committed root lockfile")
    manager = LOCKS[part][locks[0]]
    require(MANIFEST[part] in names and not any(scope_of(p) for p in names),
            "sync requires a single root project per ecosystem")
    require(not any(affects(part, p) for p in changes(root)), "commit setup inputs before sync")
    target = "node_modules" if part == "node" else ".venv"
    require(not git(root, "ls-files", "--", target), "tracked dependency directory")
    try:
        git(root, "check-ignore", "-q", "--no-index", "--", target + "/")
    except Refused as error:
        raise Refused(f"{target} must be ignored by Git") from error
    rows = git(root, "ls-files", "-v", "-z", "--", *names)
    require(all(row.startswith("H ") for row in rows.split("\0") if row),
            "hidden setup inputs require review")
    for name in names:
        # Also catch modified files hidden by a stale index or stat cache.
        data = read(root, name, 32 << 20)
        require(data == git_bytes(root, "cat-file", "blob", "HEAD:" + name), "setup inputs differ from HEAD")
    sources = set()
    if part == "node":
        manifest = json.loads(read(root, "package.json"))
        require(isinstance(manifest, dict) and not manifest.get("workspaces") and
                not npm_deps.HOOKS.intersection(manifest.get("scripts", {})) and
                not manifest.get("pnpm", {}).get("executionEnv"),
                "workspaces and install hooks require project setup")
        require(not any(os.path.lexists(root / k) for k in
                        ("pnpm-workspace.yaml", ".pnpmfile.cjs", "pnpmfile.cjs", "binding.gyp", ".npmrc")),
                "custom Node setup requires review")
        if manager == "npm":
            npm_deps.validate_project(root, summary)
        else:
            pin = manifest.get("packageManager", "").split("+", 1)[0]
            require(pin == manager + "@" + VERSIONS[manager], "unsupported or unpinned package manager")
            require(not manifest.get("optionalDependencies") and not manifest.get("peerDependencies"),
                    "peer or optional dependencies require review")
            sources.update(node_sources(manifest))
        if manager == "yarn":
            require(".yarnrc.yml" in names and read(root, ".yarnrc.yml").strip() == b"nodeLinker: node-modules",
                    "Yarn sync requires a simple node-modules linker configuration")
            require(not (root / ".yarn").is_symlink() and not os.path.lexists(root / ".yarn/install-state.gz"),
                    "existing external Yarn installation state requires review")
    else:
        require(not any(os.path.lexists(root / k) for k in ("poetry.toml", "uv.toml")),
                "custom environment location requires review")
        spec = read(root, "pyproject.toml")
        require(b"[tool.uv.workspace" not in spec and b"[tool.poetry.requires-plugins" not in spec,
                "workspaces or project plugins require review")
        # Other tools' own tables name files too, such as [tool.hatch.version] path.
        tables = re.split(rb"(?m)^(?=[ \t]*\[)", spec)
        spec = b"".join(table for table in tables
                        if not re.match(rb"\s*\[+\s*tool\s*\.(?!\s*[\"']?(?:uv|poetry)\b)", table))
        for source in re.findall(rb'\bpath\s*=\s*["\']([^"\']+)["\']', spec):
            path = source.decode()
            require(re.fullmatch(r"(?:[\w-]+/)*[\w.-]+\.whl", path), "expected a project-local wheel")
            sources.add(path)
    summary["sync_sources"] = archives(root, sources)
    return manager, summary


class Manager:
    def __init__(self, root, name, part, env, lock):
        self.root, self.name, self.part, self.lock = root, name, part, lock
        self.env = env.copy()
        for key in ("VIRTUAL_ENV", "CONDA_PREFIX", "TWIGGLE_REDIS_URL", "TWIGGLE_POSTGRES_URL"):
            self.env.pop(key, None)
        self.env.update(COREPACK_ENABLE_NETWORK="0", COREPACK_ENABLE_AUTO_PIN="0",
                        PWD=str(root), UV_PYTHON_DOWNLOADS="never",
                        UV_PROJECT_ENVIRONMENT=str(root / ".venv"),
                        POETRY_VIRTUALENVS_IN_PROJECT="true", POETRY_VIRTUALENVS_CREATE="true",
                        POETRY_NO_INTERACTION="1", POETRY_INSTALLER_ONLY_BINARY=":all:",
                        # Poetry 2.4.3 sometimes omits direct_url.json in parallel wheel installs.
                        POETRY_INSTALLER_PARALLEL="false",
                        YARN_ENABLE_SCRIPTS="false", YARN_IGNORE_PATH="1",
                        YARN_INSTALL_STATE_PATH=str(root / "node_modules/.twiggle-yarn-state.gz"),
                        YARN_NODE_LINKER="node-modules", YARN_NM_MODE="classic")
        if name == "pnpm":
            self.env.update(npm_config_manage_package_manager_versions="false",
                            npm_config_ignore_pnpmfile="true", npm_config_modules_dir="node_modules",
                            npm_config_virtual_store_dir="node_modules/.pnpm")
        if part == "node":
            for k in env:
                require(k.lower() not in {"npm_config_prefix", "npm_config_global", "npm_config_modules_dir",
                                           "npm_config_virtual_store_dir", "npm_config_node_linker",
                                           "npm_config_dir", "npm_config_lockfile_dir", "yarn_rc_filename",
                                           "yarn_plugins", "yarn_modules_folder", "npm_config_store_dir"},
                        "custom Node installation path requires review")
        else:
            require(not set(env).intersection({"UV_PROJECT", "UV_DIRECTORY", "UV_TARGET", "UV_PREFIX",
                                               "UV_CONFIG_FILE", "UV_NO_DEV", "UV_NO_SYNC", "UV_DRY_RUN",
                                               "UV_INEXACT", "UV_NO_INSTALL_PACKAGE", "UV_NO_DEFAULT_GROUPS"}),
                    "custom Python setup requires review")

    def command(self, *args, tool=None):
        tool = tool or self.name
        cmd = [tool, *args]
        if tool == "poetry":
            cmd.insert(1, "--no-plugins")
        try:
            result = subprocess.run(cmd, cwd=self.root, env=self.env, stdin=subprocess.DEVNULL,
                                    capture_output=True, pass_fds=(self.lock.fileno(),), check=False)
        except FileNotFoundError as error:
            raise Refused(f"{tool} is unavailable") from error
        if result.returncode:
            raise Failed(f"{tool} {args[0]} exited {result.returncode}; check the project's locked setup")
        return result.stdout.decode().strip()

    def context(self):
        tools = tool_evidence(self.name, self.env)
        version = self.command("--version")
        number = version.removeprefix("Poetry (version ").removeprefix("uv ").split()[0].rstrip(")")
        if self.name == "uv" and number == OFFLINE_UV:
            # GHSA-hq85-5cpj-mr62: legacy uv may still use a revoked trust root.
            require(self.env.get("UV_OFFLINE") in ("1", "true"),
                    "upgrade to uv 0.14.0 or use UV_OFFLINE=1 with uv 0.12.15")
        else:
            require(self.name == "npm" or number == VERSIONS[self.name], "unsupported manager version")
        if self.part == "node":
            pin = json.loads(read(self.root, "package.json")).get("packageManager")
            require((not pin and self.name == "npm") or
                    (pin and pin.split("+", 1)[0] == self.name + "@" + number),
                    "pin packageManager to the installed Node package manager and version")
            runtime = self.command("--version", tool="node")
        else:
            runtime = (sys.version, shutil.which("python3"), self.env.get("PATH"))
        settings = {k: v for k, v in self.env.items()
                    if k.upper().startswith(("NPM_CONFIG_", "NODE_", "PNPM_", "YARN_") if self.part == "node"
                                            else ("PYTHON", "UV_", "POETRY_", "PYENV_"))}
        pins = [".node-version", ".nvmrc"] if self.part == "node" else [".python-version"]
        pins.extend([".tool-versions", "mise.toml", ".mise.toml"])
        pinned = {pin: read(self.root, pin).hex() for pin in pins if os.path.lexists(self.root / pin)}
        return digest([self.name, version, tools, runtime, pinned, platform.system(),
                       platform.machine(), INSTALL[self.name], settings])

    def install(self):
        if self.name == "poetry":
            self.command("check", "--lock")
        self.command(*INSTALL[self.name])

    def verify(self):
        try:
            return getattr(sync_verify, self.name)(self.root, self.command)
        except (KeyError, IndexError, ValueError, TypeError, AttributeError, RecursionError) as error:
            raise Refused(f"unsupported {self.name} dependency graph; review the installation") from error
