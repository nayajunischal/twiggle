"""Preflight must be observational even with a live peer or a lost chat receipt."""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import preflight
from registry import Registry, reserve


class Preflight(RepoCase):
    def preview(self, *args):
        return self.cli("preflight", "--json", *args)

    def test_cold_clone_has_no_side_effects_or_disclosures(self):
        probe = self.repo.parent / "commands"
        probe.mkdir()
        for name in ("docker", "npm", "uv", "yarn", "make", "node"):
            binary = probe / name
            binary.write_text("#!/bin/sh\ntouch \"$SENTINEL\"\nexit 1\n")
            binary.chmod(0o755)
        self.env.update(PATH=str(probe) + os.pathsep + self.env["PATH"], SENTINEL=str(probe / "ran"))
        self.git("remote", "add", "origin", "file:///unreachable")
        (self.repo / ".env").write_text("DATABASE_URL=private-value")
        before = self.git("show-ref")
        flags = ["full stack preview private-hint", "--services", "postgres,redis", "--shared", "queue"]
        result = self.preview(*flags)
        self.assertEqual(result["workspace"]["action"], "create")
        self.assertEqual(result["decision"], "defer_live")
        self.assertEqual(result["setup_required"], ["node"])
        self.assertEqual(result["services"], {"postgres": "unverified", "redis": "unverified", "queue": "shared"})
        text = subprocess.check_output([CLI, "preflight", *flags], cwd=self.repo, env=self.env, text=True)
        self.assertIn("DEFER LIVE", text)
        for private in ("private-hint", "private-value", str(self.repo)):
            self.assertNotIn(private, text + json.dumps(result))
        self.assertEqual(self.git("show-ref"), before)
        self.assertEqual(set(self.repo.parent.iterdir()), {self.repo, probe})
        self.assertFalse((probe / "ran").exists())
        self.assertFalse((self.repo / ".git/twiggle").exists())
        self.assertFalse((self.repo / ".git/worktrees").exists())

    def test_matching_slot_and_dirty_slot_predict_actual_reservations(self):
        task = self.acquire("first")
        self.cli("run", "--prepare-part", "node", task["lease"], "--", "mkdir", "node_modules")
        self.cli("release", task["lease"])
        home = self.repo / ".git/twiggle"

        def snapshot():
            return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in home.iterdir() if p.is_file()}

        before = snapshot()
        report = self.preview("--needs", "node")
        self.assertEqual(report["components"], {"node": "matched"})
        self.assertFalse(report["preparation_matches"])
        self.assertEqual(report["workspace"]["id"], task["id"])
        self.assertEqual(self.preview("--fresh")["workspace"]["action"], "create")
        self.assertEqual(snapshot(), before)
        peer = self.acquire("peer", "--needs", "node")
        self.assertEqual(peer["id"], report["workspace"]["id"])
        self.assertEqual(self.preview("--needs", "node")["setup_required"], ["node"])
        self.cli("release", peer["lease"])
        (Path(peer["path"]) / ".env").write_text("private")
        report = self.preview("--needs", "node")
        self.assertEqual(report["workspace"]["action"], "create")
        self.assertIn(peer["id"], report["workspace"]["skipped"])
        self.assertNotIn(".env", json.dumps(report))
        self.assertNotEqual(self.acquire("next", "--needs", "node")["id"], peer["id"])

    def test_chat_handle_rechecks_actual_inputs_and_expires(self):
        for name in ("OPENCODE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "TWIGGLE_SESSION"):
            self.env.pop(name, None)
        self.env["CODEX_THREAD_ID"] = str(uuid.uuid4())
        self.cli("enable")
        task = self.cli("work", "codex", "private-task", "--needs", "node", "--compact")
        lease = task["lease"]
        self.cli("run", "--prepare", lease, "--", "mkdir", "node_modules")
        before = self.preview("--lease", lease)
        self.assertEqual(before["decision"], "ready")
        self.assertTrue(before["preparation_matches"])
        self.assertNotIn(lease, json.dumps(before))
        self.assertNotIn("private-task", json.dumps(before))
        lock = Path(task["path"]) / "package-lock.json"
        lock.write_text('{"changed":true}')
        changed = self.preview("--lease", lease, "--live")
        self.assertEqual(changed["components"]["node"], "stale")
        self.assertEqual(changed["decision"], "defer_live")
        self.assertEqual(changed["services"], {"application": "unverified"})
        self.assertEqual(self.cli("current")["id"], task["id"])
        self.git("restore", "package-lock.json", cwd=task["path"])
        self.cli("release", lease)
        self.cli("preflight", "--lease", lease, error="expired")

    def test_prediction_matches_explained_allocation_and_never_combines_slots(self):
        (self.repo / "pyproject.toml").touch()
        (self.repo / ".gitignore").write_text("node_modules/\n.venv/\n")
        self.git("add", ".")
        self.git("commit", "-qm", "mixed")
        frontend, backend, empty = [self.acquire(name) for name in ("ui", "api", "docs")]
        self.cli("run", "--prepare-part", "node", frontend["lease"], "--", "mkdir", "node_modules")
        self.cli("run", "--prepare-part", "python", backend["lease"], "--", sys.executable,
                 "-m", "venv", "--without-pip", ".venv")
        for task in (frontend, backend, empty):
            self.cli("release", task["lease"])
        self.age_slots(frontend["id"], backend["id"])
        split = self.preview("--needs", "node,python")["workspace"]
        self.assertEqual(len(split["unmatched_components"]), 1)
        self.assertEqual(split["unavailable_components"], [])
        report = self.preview("--live", "--services", "postgres,redis")
        self.assertIn(report["workspace"]["id"], (frontend["id"], backend["id"]))
        self.assertEqual(len(report["setup_required"]), 1)
        self.assertEqual(report["decision"], "defer_live")
        text = subprocess.check_output([CLI, "preflight", "--explain"], cwd=self.repo, env=self.env, text=True)
        self.assertIn(empty["id"], text)
        self.assertNotIn(empty["path"], text)
        chosen = self.acquire("new-preview", "--explain")
        self.assertEqual(report["workspace"]["candidates"], chosen["selection"]["candidates"])
        self.assertEqual(chosen["id"], report["workspace"]["id"])
        other = self.preview("--live")["workspace"]
        self.assertEqual(other["candidates"][chosen["id"]], {"reason": "reserved"})
        self.assertNotIn(other["id"], (chosen["id"], empty["id"]))

    def test_full_pool_reports_blockers_without_creating_another_checkout(self):
        tasks = [self.acquire(f"task-{i}") for i in range(8)]
        before = self.git("worktree", "list", "--porcelain")
        report = self.preview("--live")
        self.assertEqual(report["decision"], "blocked")
        self.assertEqual(report["workspace"]["reason"], "pool full")
        self.assertEqual(report["workspace"]["candidates"], {t["id"]: {"reason": "reserved"} for t in tasks})
        self.assertEqual(self.git("worktree", "list", "--porcelain"), before)

    def test_actual_live_locks_and_conservative_pressure_policy(self):
        reg = Registry(self.repo)
        with reg.locked():
            pass
        with reserve(reg.home / "live-3.lock"):
            result = self.preview("--services", "queue")
            self.assertEqual(result["resources"]["live"], 1)
            self.assertEqual(result["services"], {"queue": "unsupported"})
            self.assertFalse((reg.home / "live-1.lock").exists())
        self.assertEqual(self.preview("--cold")["resources"]["live"], 0)
        args = SimpleNamespace(task="preview", live=True, services="none", shared=None,
                               lease=None, fresh=False, cold=True, needs=None)
        for flag in (True, None, False):
            resources = {"pressure": {"memory": flag}, "scheduled_limit": 2}
            with patch.object(preflight, "budget", return_value=resources):
                report = preflight.report(Registry(self.repo, "HEAD"), args, None)
            self.assertEqual(report["decision"], "ready" if flag is False else "defer_live")

    def test_scoped_needs_and_invalid_declarations(self):
        root = self.repo / "services/core"
        root.mkdir(parents=True)
        (root / "pyproject.toml").touch()
        (root / "uv.lock").touch()
        self.git("add", ".")
        self.git("commit", "-qm", "nested")
        self.assertEqual(self.preview()["setup_required"], ["node", "python:services/core"])
        self.assertEqual(self.preview("test services/core/api.py")["needs"], ["python:services/core"])
        self.assertEqual(self.preview("edit docs")["components"], {})
        self.cli("preflight", "--needs", "python:missing", error="no recognized")
        self.cli("preflight", "--services", "unrecognized", error="expected")
        self.cli("preflight", "--shared", "postgres", "--services", "none", error="conflicts")
        self.assertFalse((self.repo / ".git/twiggle").exists())
