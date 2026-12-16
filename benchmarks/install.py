#!/usr/bin/env python3
"""Rehearse a portable skill install and optional upgrade in an isolated home."""

import argparse
import json
import os
import subprocess
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def exercise(home, previous):
    repo = home / "test project"
    repo.mkdir()
    cli = home / ".local/bin/twiggle"
    cli.parent.mkdir(parents=True)
    current = home / "installed skill"
    cli.symlink_to(current / "scripts/twiggle.py")
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "TMPDIR": str(home),
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "CODEX_THREAD_ID": str(uuid.uuid4())}

    def run(*args, cwd=repo, expected=0):
        result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, timeout=60, check=False)
        if result.returncode != expected:
            raise RuntimeError(f"{Path(args[0]).name} {args[1]} returned {result.returncode}: {result.stderr}")
        return result.stdout.strip()

    def install(ref):
        revision = run("git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}", cwd=ROOT)
        folder = home / "staged"
        folder.mkdir()
        archive = home / "skill.tar"
        run("git", "archive", "-o", archive, f"{revision}:skills/twiggle", cwd=ROOT)
        run("tar", "-xf", archive, cwd=folder)
        # setup links to the resolved skill directory. Keep that path stable on upgrade.
        if current.exists():
            current.rename(home / "previous")
        folder.rename(current)
        return revision

    run("git", "init", "-q", "-b", "main")
    (repo / ".gitignore").write_text("build/\n")
    run("git", "add", ".gitignore")
    run("git", "-c", "user.name=Pilot", "-c", "user.email=pilot@example.org",
        "commit", "--allow-empty", "-qm", "base")
    note = repo / "notes.txt"
    note.write_text("unfinished")
    first = install(previous or "HEAD")
    run(cli, "setup", "--check", expected=1)
    run(cli, "setup")
    run(cli, "setup", "--check")
    run(cli, "work", "codex", "task/disabled", expected=1)
    run(cli, "enable")
    ticket = json.loads(run(cli, "work", "codex", "task/install", "--compact"))
    build = Path(ticket["path"]) / "app/build"
    build.mkdir(parents=True)
    (build / "bundle").write_text("prior output")
    revision = install("HEAD") if previous else first
    if previous:
        run(cli, "setup")
    run(cli, "setup", "--check")
    run(cli, "--brief")
    receipt = json.loads(run(cli, "current"))
    if any(receipt[key] != ticket[key] for key in ("lease", "branch", "path", "id")):
        raise RuntimeError("Reservation changed during installation")
    released = json.loads(run(cli, "release", receipt["lease"]))
    saved = Path(released["output_archive"]) / "app/build/bundle"
    if build.exists() or saved.read_text() != "prior output":
        raise RuntimeError("Release did not isolate the existing build")
    run(cli, "disable")
    run(cli, "demo")
    run(cli, "setup", "--remove")
    run(cli, "setup", "--check", expected=1)
    if any((home / name / "skills/twiggle").is_symlink() for name in (".claude", ".agents")):
        raise RuntimeError("Personal skill link remained after removal")
    if run("git", "status", "--porcelain") != "?? notes.txt" or note.read_text() != "unfinished":
        raise RuntimeError("Primary checkout changed")
    print(f"Passed: {first} -> {revision}" if previous else f"Passed: clean install of {revision}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-revision", help="first install this trusted local revision and reserve a slot")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="twiggle-install-") as tmp:
        exercise(Path(tmp).resolve(), args.from_revision)
