"""Upgrade only the verified component on a managed lease, never during preflight."""

import json
import sys
from pathlib import Path

from test_twiggle import RepoCase


class Adoption(RepoCase):
    def setUp(self):
        super().setUp()
        (self.repo / ".gitignore").write_text(".venv/\nnode_modules/\n")
        (self.repo / "api").mkdir()
        (self.repo / "api/pyproject.toml").touch()
        (self.repo / "api/uv.lock").touch()
        (self.repo / "verify.py").write_text(
            "import sys, pathlib\n"
            "assert pathlib.Path(sys.prefix) == pathlib.Path.cwd() / 'api/.venv'\n"
            "print('checked')\n")
        self.git("add", ".")
        self.git("commit", "-qm", "scoped environment")
        self.part = "python:api"
        task = self.acquire("adoption", "--needs", self.part)
        self.lease = task["lease"]
        self.root = Path(task["path"])
        self.cli("run", "--prepare-part", "node", self.lease, "--", "mkdir", "node_modules")
        self.cli("run", "--prepare-part", self.part, self.lease, "--", sys.executable,
                 "-m", "venv", "--without-pip", "api/.venv")
        self.registry = self.repo / ".git/twiggle/registry.json"
        data = json.loads(self.registry.read_text())
        old = data["slots"][task["id"]]["components"][self.part]
        del old["venv"], old["python_context"], old["tree"]  # As an older version recorded it.
        self.registry.write_text(json.dumps(data))
        self.env["UV_NO_PROGRESS"] = "0" if self.env.get("UV_NO_PROGRESS") == "1" else "1"
        self.args = ["adopt", self.part, self.lease, "--"]

    def test_verified_adoption_survives_release_without_an_install(self):
        cfg = self.root / "api/.venv/pyvenv.cfg"
        original = cfg.stat()
        before = self.cli("preflight", "--lease", self.lease, "--json")
        self.assertEqual(before["review_required"], [self.part])
        adopted = self.cli(*self.args, "verify.py")
        self.assertEqual(adopted["action"], "adopted")
        self.assertNotIn(self.lease, json.dumps(adopted))
        self.assertNotIn("verify.py", self.registry.read_text())
        self.cli(*self.args, "verify.py", error="legacy Python record")
        self.cli("release", self.lease)
        self.cli(*self.args, "verify.py", error="expired")
        self.env["UV_NO_PROGRESS"] = "1" if self.env["UV_NO_PROGRESS"] == "0" else "0"
        peer = self.acquire("peer", "--needs", self.part)
        self.assertEqual(peer["id"], adopted["id"])
        self.assertEqual(peer["matching_components"], ["node", self.part])
        self.assertFalse(peer["preparation_matches"])
        self.assertEqual(peer["python_checks"][self.part]["status"], "revalidated")
        self.assertEqual((cfg.stat().st_ino, cfg.stat().st_mtime_ns), (original.st_ino, original.st_mtime_ns))

    def test_failure_changed_inputs_and_replacement_never_upgrade(self):
        before = self.registry.read_bytes()
        self.cli(*self.args, "true", error="verification script")
        self.cli(*self.args, "-m", "unittest", "--help", error="trusted Python check")
        self.cli(*self.args, "-m", "pip", "install", error="verification script")
        self.cli("adopt", "node", self.lease, "--", "verify.py", error="only legacy Python")
        (self.root / "verify.py").write_text("raise SystemExit(1)\n")
        self.cli(*self.args, "verify.py", error="verification failed")
        (self.root / "verify.py").write_text("open('api/uv.lock','w').write('changed')\n")
        self.cli(*self.args, "verify.py", error="setup inputs changed")
        self.git("restore", "api/uv.lock", cwd=self.root)
        (self.root / "verify.py").write_text("open('api/.venv/pyvenv.cfg','a').write('prompt = new\\n')\n")
        self.cli(*self.args, "verify.py", error="changed during verification")
        (self.root / "api/.venv").rename(self.root / "api/backup")
        self.cli(*self.args, "verify.py", error="missing or replaced")
        self.assertEqual(self.registry.read_bytes(), before)
