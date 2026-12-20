#!/usr/bin/env python3
"""Audit both archives, then exercise the actual installed tool in a disposable home.

Run with Python 3.11+ and uv after the hash-locked build in docs/releasing.md.
"""

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import tarfile
import tempfile
import uuid
import zipfile
from email.parser import BytesParser
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
NAME = f"twiggle-{VERSION}"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def metadata(data):
    message = BytesParser().parsebytes(data)
    require(message["Name"] == "twiggle" and message["Version"] == VERSION, "unexpected project metadata")
    require(message["Requires-Python"] == ">=3.9" and not message.get_all("Requires-Dist"), "unexpected dependencies")
    require(message["License-Expression"] == "Apache-2.0", "license mismatch")


def compare(actual, expected):
    require(set(actual) == set(expected), f"unexpected or missing entries: {set(actual) ^ set(expected)}")
    for name, path in expected.items():
        if path is not None:
            source = ROOT / path
            require(not source.is_symlink() and source.read_bytes() == actual[name], f"payload mismatch: {name}")


def inspect(folder):
    wheel = folder / f"{NAME}-py3-none-any.whl"
    sdist = folder / f"{NAME}.tar.gz"
    require(set(folder.iterdir()) - {folder / ".gitignore"} == {sdist, wheel}, "expected exactly two distributions")
    data = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["hatch"]["build"]["targets"]["wheel"]
    files = data["shared-data"]
    scripts = data["shared-scripts"]
    require(scripts == {"packaging/twiggle": "twiggle"}, "unexpected launcher")
    for src, dest in files.items():
        require(src.startswith("skills/twiggle/") and dest == "share/" + src.removeprefix("skills/")
                and ".." not in Path(src).parts, "unsafe skill mapping")
    expected = {name: name for name in (*files, *scripts, "pyproject.toml", "packaging/README.md",
                                        "LICENSE", "NOTICE", "SECURITY.md", ".gitignore")}
    with tarfile.open(sdist) as archive:
        sources = {}
        for member in archive:
            require(member.isfile() and member.name.startswith(NAME + "/"), "unsafe sdist entry")
            name = member.name.removeprefix(NAME + "/")
            require(name not in sources, "duplicate sdist entry")
            sources[name] = archive.extractfile(member).read()
        compare(sources, {**expected, "PKG-INFO": None})
        metadata(sources["PKG-INFO"])

    dist = NAME + ".dist-info/"
    expected_wheel = {f"{NAME}.data/data/{dest}": src for src, dest in files.items()}
    expected_wheel[f"{NAME}.data/scripts/twiggle"] = "packaging/twiggle"
    expected_wheel.update({dist + "licenses/" + name: name for name in ("LICENSE", "NOTICE")})
    with zipfile.ZipFile(wheel) as archive:
        payload = {}
        for member in archive.infolist():
            require(not stat.S_ISLNK(member.external_attr >> 16) and member.filename not in payload,
                    "linked or duplicate wheel entry")
            payload[member.filename] = archive.read(member)
        compare(payload, {**expected_wheel, **{dist + key: None for key in ("METADATA", "RECORD", "WHEEL")}})
        metadata(payload[dist + "METADATA"])
    for path in (wheel, sdist):
        print(hashlib.sha256(path.read_bytes()).hexdigest(), path.name, flush=True)
    return wheel, expected


def rehearse(wheel, sources, home):
    sys.path.insert(0, str(ROOT / "tests"))
    import sync_fixture

    repo = home / "sample project"
    repo.mkdir()
    cli = home / "bin/twiggle"
    env = sync_fixture.offline({"HOME": str(home), "PATH": os.environ["PATH"], "TMPDIR": str(home),
                                "UV_TOOL_BIN_DIR": str(cli.parent), "UV_TOOL_DIR": str(home / "tools"),
                                "UV_NO_CONFIG": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                                "CODEX_THREAD_ID": str(uuid.uuid4())})

    def run(*args, cwd=repo, extra=None):
        result = subprocess.run(args, env={**env, **(extra or {})}, cwd=cwd, capture_output=True,
                                text=True, timeout=90, check=False)
        require(result.returncode == 0, f"{Path(args[0]).name} {args[1]} failed: {result.stderr}")
        return result.stdout.strip()

    def install(path, version):
        run("uv", "tool", "install", "--no-index", "--force", "--python", sys.executable, path)
        require(run(cli, "--version") == "twiggle " + version, "unexpected installed CLI version")

    def commit():
        run("git", "add", ".")
        run("git", "-c", "user.name=Tester", "-c", "user.email=test@example.org", "commit", "-qm", "fixture")

    # Build an adjacent local development version without publishing it or
    # modifying the candidate. Reuse only the build cache, never a user tool.
    fixture = home / "upgrade"
    for name in sources:
        dest = fixture / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        source = ROOT / name
        dest.write_bytes(source.read_bytes())
        dest.chmod(source.stat().st_mode & 0o777)
    later = VERSION + ".post1"
    for name in ("pyproject.toml", "skills/twiggle/scripts/cli_args.py"):
        path = fixture / name
        path.write_text(path.read_text().replace(VERSION, later))
    cache = run("uv", "cache", "dir", extra={"HOME": os.environ["HOME"],
                                            **{k: os.environ[k] for k in ("XDG_CACHE_HOME", "UV_CACHE_DIR")
                                               if k in os.environ}})
    run("uv", "build", "--wheel", "--python", sys.executable, "--build-constraints", ROOT / ".github/build.txt",
        "--require-hashes", cwd=fixture, extra={"UV_CACHE_DIR": cache})

    install(wheel, VERSION)
    run(cli, "demo")
    (repo / "sitecustomize.py").write_text("raise SystemExit('unexpected startup import')\n")
    require(run(cli, "--version", extra={"PYTHONPATH": str(repo)}) == "twiggle " + VERSION, "unsafe launcher")
    (repo / "sitecustomize.py").unlink()
    run("git", "init", "-qb", "main")
    sync_fixture.project(repo, "uv", sync_fixture.INITIAL, env)
    commit()
    run(cli, "setup")
    run(cli, "setup", "--check")
    run(cli, "enable")
    link = home / ".agents/skills/twiggle"
    require((link / "scripts/opencode/index.js").is_file(), "missing integration")
    task = json.loads(run(cli, "work", "codex", "task/packaged", "--compact"))
    for path, version in ((next((fixture / "dist").glob("*.whl")), later), (wheel, VERSION)):
        install(path, version)
        run(cli, "setup", "--check")
        require(json.loads(run(cli, "current"))["lease"] == task["lease"], "reservation changed")
    for expected in ("installed", "reused"):
        result = json.loads(run(cli, "sync", "--needs", "python", "--json", task["lease"]))
        require(result["verified"] and result["action"] == expected, "unexpected offline sync result")
    run(cli, "run", "--level", "test", "--needs", "python", task["lease"], "--",
        ".venv/bin/python", "-c", "import twstable")
    run(cli, "release", task["lease"])
    run(cli, "disable")
    run(cli, "setup", "--remove")
    run("uv", "tool", "uninstall", "twiggle")
    require(not any(os.path.lexists(path) for path in (link, cli, home / ".claude/skills/twiggle")),
            "stale command or skill link after removal")
    require(not run("git", "status", "--porcelain"), "changed the primary checkout")
    print("Passed: archive contents, install, setup, upgrade, rollback, offline sync, guarded run and removal")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="twiggle-wheel-") as tmp:
        rehearse(*inspect(args.folder.resolve()), Path(tmp).resolve())
