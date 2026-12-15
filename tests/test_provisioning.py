"""Exercise resource boundaries on real leases with controlled pressure signals."""

import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import preflight
import provisioning
import twiggle
from discovery import Refused


class Provisioning(RepoCase):
    def setUp(self):
        super().setUp()
        (self.repo / "requirements.txt").touch()
        (self.repo / ".gitignore").write_text(".venv/\nnode_modules/\n")
        self.git("add", ".")
        self.git("commit", "-qm", "mixed")

    def invoke(self, *args, memory=False):
        resources = {"pressure": {"memory": memory, "disk": False, "cpu": False}, "scheduled_limit": 3}
        output = io.StringIO()
        with patch.object(sys, "argv", ["twiggle", "-C", str(self.repo), *args]), \
                patch.object(provisioning, "budget", return_value=resources), \
                patch.object(preflight, "budget", return_value=resources), redirect_stdout(output):
            self.assertEqual(twiggle.main(), 0)
        return json.loads(output.getvalue()) if output.getvalue() else None

    def test_read_and_edit_require_no_setup_or_registry(self):
        read = self.cli("preflight", "--level", "read", "--json")
        self.assertEqual(read["workspace"]["action"], "none")
        self.assertEqual(read["provisioning"]["recommended"], "read")
        edit = self.cli("preflight", "python", "--level", "edit", "--json")
        self.assertEqual(edit["components"], {})
        self.assertTrue(edit["cold"])
        self.assertFalse((self.repo / ".git/twiggle").exists())
        self.cli("preflight", "--level", "read", "--live", error="only preview and full")
        self.cli("preflight", "--level", "full", "--needs", "python", error="every recognized component")

    def test_lazy_setup_and_targeted_check_under_pressure(self):
        task = self.acquire("test", "--needs", "node")
        path, lease = Path(task["path"]), task["lease"]
        setup = ["run", "--level", "test", "--prepare-part", "node", lease, "--"]
        for flag in (True, None):
            report = self.invoke("preflight", "--lease", lease, "--level", "test", "--json", memory=flag)
            self.assertEqual(report["decision"], "defer_setup")
            self.assertEqual(report["provisioning"]["prepare"], [])
            with self.assertRaisesRegex(Refused, "deferred"):
                self.invoke(*setup, "mkdir", "node_modules", memory=flag)
            self.assertFalse((path / "node_modules").exists())
        self.invoke(*setup, "mkdir", "node_modules")
        self.assertEqual(self.invoke(*setup, "touch", "should-not-run", memory=True)["action"], "reused")
        self.assertFalse((path / "should-not-run").exists())
        report = self.invoke("preflight", "full stack", "--lease", lease, "--level", "test", "--json", memory=True)
        self.assertEqual((report["decision"], report["needs"]), ("ready", ["node"]))
        self.invoke("run", "--level", "test", lease, "--", "touch", "passed", memory=True)
        self.assertTrue((path / "passed").exists())
        with self.assertRaisesRegex(Refused, "python"):
            self.invoke("run", "--level", "test", "--needs", "python", lease, "--", "touch", "wrong")
        self.assertFalse((path / "wrong").exists())
        self.assertFalse((path / ".venv").exists())
        full = self.invoke("preflight", "--level", "full", "--lease", lease, "--services", "none",
                           "--json", memory=True)
        self.assertEqual(full["decision"], "defer_live")
        self.assertEqual(full["provisioning"]["recommended"], "test")
        self.assertEqual(full["provisioning"]["matched"], ["node"])
        self.assertEqual(full["provisioning"]["prepare"], [])
        self.assertEqual(full["setup_required"], ["python"])
        self.assertFalse(list((self.repo / ".git/twiggle").glob("live-*.lock")))

    def test_live_requires_isolation_evidence_capacity_and_appropriate_roots(self):
        task = self.acquire("preview", "--needs", "node")
        lease = task["lease"]
        self.invoke("run", "--level", "test", "--prepare-part", "node", lease, "--", "mkdir", "node_modules")
        for args in ([], ["--services", "postgres"]):
            self.cli("run", "--level", "preview", *args, lease, "--", "true", error="declare --services")
        self.cli("preflight", "--level", "full", "--services", "redis", "--shared", "queue",
                 "--isolated", error="without shared endpoints")
        clear = self.invoke("preflight", "--level", "preview", "--lease", lease, "--services", "redis",
                            "--isolated", "--json")
        self.assertEqual(clear["services"], {"redis": "declared_isolated"})
        self.assertEqual(clear["decision"], "ready")
        with self.assertRaisesRegex(Refused, "deferred"):
            self.invoke("run", "--level", "preview", "--services", "none", lease, "--", "true", memory=True)
        with self.assertRaisesRegex(Refused, "python"):
            self.invoke("run", "--level", "full", "--services", "none", lease, "--", "true")
        self.assertFalse(list((self.repo / ".git/twiggle").glob("live-*.lock")))
        self.invoke("run", "--level", "preview", "--services", "none", lease, "--",
                    sys.executable, "-c", "import os; assert os.environ['TWIGGLE_SLOT']")
        self.assertFalse(self.cli("check", lease)["running"])
        self.cli("release", lease)

    def test_existing_unrecorded_directory_is_never_overwritten(self):
        task = self.acquire("keep")
        directory = Path(task["path"]) / "node_modules"
        directory.mkdir()
        with self.assertRaisesRegex(Refused, "requires review"):
            self.invoke("run", "--level", "test", "--prepare-part", "node", task["lease"],
                        "--", "touch", "node_modules/bad")
        self.assertFalse((directory / "bad").exists())
