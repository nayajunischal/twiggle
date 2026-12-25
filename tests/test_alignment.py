"""Clone approvals must change real child environments, never just comparisons."""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

from test_twiggle import CLI, RepoCase

NAMES = ["PYTHONPATH", "PYENV_ROOT"]
PART = "python:api"
VERIFY = """\
import os, pathlib, sys
assert not {'PYTHONPATH', 'PYENV_ROOT'}.intersection(os.environ)
assert os.environ['PYENV_VERSION'] == 'system'
assert pathlib.Path(sys.prefix) == pathlib.Path.cwd() / 'api/.venv'
print(42)
"""


class Alignment(RepoCase):
    def setUp(self):
        super().setUp()
        for key in ("TWIGGLE_SESSION", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID"):
            self.env.pop(key, None)
        self.env.update(CLAUDE_CODE_SESSION_ID=str(uuid.uuid4()), PYTHONPATH="private-imports",
                        PYENV_ROOT="private-root", PYENV_VERSION="system")
        (self.repo / "api").mkdir()
        (self.repo / "api/pyproject.toml").touch()
        (self.repo / "api/uv.lock").touch()
        (self.repo / ".gitignore").write_text(".venv/\n")
        (self.repo / "verify.py").write_text(VERIFY)
        self.git("add", ".")
        self.git("commit", "-qm", "scoped fixture")
        self.home = self.repo / ".git/twiggle"
        self.policy = self.home / "python-unset.json"
        self.registry = self.home / "registry.json"

    def preview(self, *flags):
        return self.cli("preflight", "--level", "test", "--needs", PART, "--json", *flags)

    def setup_python(self, task):
        self.cli("run", "--prepare-part", PART, task["lease"], "--", sys.executable,
                 "-m", "venv", "--without-pip", "api/.venv")

    def test_opt_in_names_only_shared_by_worktrees_not_clones(self):
        self.assertEqual(self.cli("align", "show")["unset"], [])
        self.assertEqual(self.preview()["python_alignment"], [])
        self.assertFalse(self.home.exists())
        for names in (["PATH"], ["PYENV_VERSION"], ["PYTHONPATH", "PYTHONPATH"], ["PYTHONPATH=private"]):
            result = subprocess.run([CLI, "align", "set", *names], cwd=self.repo, env=self.env,
                                    capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("private", result.stderr + result.stdout)
        self.assertFalse(self.home.exists())
        self.assertEqual(self.cli("align", "set", *reversed(NAMES))["unset"], NAMES)
        self.assertEqual(json.loads(self.policy.read_bytes()), NAMES)
        self.assertEqual(self.policy.stat().st_mode & 0o777, 0o600)
        other = self.repo.parent / "other"
        self.git("clone", "-q", str(self.repo), other)
        self.assertEqual(self.cli("align", "show", cwd=other)["unset"], [])
        self.assertEqual(self.git("status", "--porcelain"), "")
        task = self.acquire("one")
        self.assertEqual(self.cli("align", "show", cwd=task["path"])["unset"], NAMES)
        self.cli("align", "remove", cwd=task["path"], error="primary checkout")
        self.cli("align", "set", "PYTHONPATH", error="idle")
        self.cli("align", "remove", error="idle")
        self.cli("release", task["lease"])
        self.cli("align", "set", "PYTHONPATH")
        task = self.acquire("two")
        self.cli("run", task["lease"], "--", sys.executable, "-c",
                 "import os; assert 'PYTHONPATH' not in os.environ and os.environ['PYENV_ROOT']=='private-root'")
        self.cli("release", task["lease"])
        self.assertEqual(self.cli("align", "remove")["unset"], [])
        self.assertFalse(self.policy.exists())
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_scoped_setup_ranking_cross_chat_guards_and_rollback(self):
        self.cli("enable")
        self.cli("align", "set", *NAMES)
        warm = self.cli("work", "claude", "prepare", "--compact", "--needs", PART)
        self.cli("run", "--prepare-part", PART, warm["lease"], "--", sys.executable, "-c",
                 "import os,venv; assert not {'PYENV_ROOT','PYTHONPATH'} & os.environ.keys(); "
                 "venv.create('api/.venv', with_pip=False)")
        self.cli("release", warm["lease"])
        self.cli("align", "remove")
        self.assertEqual(self.preview()["decision"], "review")
        other = self.acquire("different", "--fresh")
        self.setup_python(other)
        self.cli("release", other["lease"])
        self.assertEqual(self.preview()["workspace"]["id"], other["id"])
        before = self.registry.read_bytes()
        self.cli("align", "set", *NAMES)
        del self.env["CLAUDE_CODE_SESSION_ID"], self.env["PYENV_ROOT"]
        self.env.update(CODEX_THREAD_ID=str(uuid.uuid4()), PYTHONPATH="private-peer")
        report = self.preview()
        self.assertEqual(report["workspace"]["id"], warm["id"])
        self.assertEqual(report["python_checks"][PART]["status"], "exact")
        self.assertEqual(report["python_alignment"], NAMES)
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertNotIn("private-", json.dumps(report) + self.policy.read_text() + self.registry.read_text())
        peer = self.cli("work", "codex", "reuse", "--compact", "--needs", PART, "--explain")
        self.assertEqual(peer["selection"]["candidates"], report["workspace"]["candidates"])
        lease = peer["lease"]
        self.assertEqual(self.cli("current")["lease"], lease)
        self.assertEqual(self.preview("--lease", lease)["decision"], "ready")
        self.assertEqual(self.cli("check", lease)["python_alignment"], NAMES)
        self.assertEqual(self.cli("run", "--level", "test", "--prepare-part", PART, lease, "--", "false")["action"],
                         "reused")
        test = ["run", "--level", "test", "--needs", PART, lease, "--", "api/.venv/bin/python", "-B", "verify.py"]
        self.assertEqual(self.cli(*test), 42)
        for name in ("PYENV_VERSION", "PYTHONUNKNOWN", "UV_PYTHON", "VIRTUAL_ENV"):
            previous = self.env.copy()
            self.env[name] = "private-difference"
            if name == "PYTHONUNKNOWN":  # test_python_env previews the others.
                self.assertEqual(self.preview("--lease", lease)["decision"], "review")
            self.cli(*test, error="verify required components")
            self.env = previous
        self.cli("release", lease)
        self.cli("align", "remove")
        self.assertFalse(self.preview()["matching_components"])

    def test_alignment_does_not_rewrite_or_bypass_legacy_adoption(self):
        task = self.acquire("seed")
        self.setup_python(task)
        self.cli("release", task["lease"])
        data = json.loads(self.registry.read_bytes())
        mark = data["slots"][task["id"]]["components"][PART]
        del mark["python_context"], mark["venv"], mark["tree"]  # As an older version recorded it.
        self.registry.write_text(json.dumps(data))
        before = self.registry.read_bytes()
        self.cli("align", "set", *NAMES)
        self.assertEqual(self.preview()["python_checks"][PART]["changes"], ["legacy context unavailable"])
        self.assertEqual(self.registry.read_bytes(), before)
        lease = self.acquire("verify", "--needs", PART)["lease"]
        self.cli("adopt", PART, lease, "--", "verify.py")
        self.assertEqual(self.cli("check", lease)["python_checks"][PART]["status"], "exact")
        cfg = Path(task["path"]) / "api/.venv/pyvenv.cfg"
        cfg.write_text(cfg.read_text() + "prompt = different\n")
        self.assertEqual(self.preview("--lease", lease)["python_checks"][PART]["status"], "stale")
        self.cli("release", lease)

    def test_malformed_or_linked_policy_fails_closed_but_release_still_works(self):
        task = self.acquire("leased")
        for data in (b'["PATH"]', b'["PYTHONPATH","PYTHONPATH"]', b"[]", b"not json", b"x" * 257):
            self.policy.write_bytes(data)
            self.cli("preflight", "--json", error="alignment")
            self.cli("run", task["lease"], "--", "touch", "forbidden", error="alignment")
        self.policy.unlink()
        target = self.repo.parent / "elsewhere"
        target.write_text('["PYTHONPATH"]')
        self.policy.symlink_to(target)
        self.cli("align", "set", *NAMES, error="alignment")
        self.cli("align", "remove", error="alignment")
        self.cli("check", task["lease"], error="alignment")
        self.assertFalse((Path(task["path"]) / "forbidden").exists())
        self.cli("release", task["lease"])
        self.assertTrue(self.policy.is_symlink())
        self.assertEqual(target.read_text(), '["PYTHONPATH"]')

    def test_entrypoints_ignore_import_path_before_loading_policy(self):
        trap = self.repo.parent / "trap"
        trap.mkdir()
        (trap / "json.py").write_text("raise SystemExit('unexpected import')\n")
        self.env["PYTHONPATH"] = str(trap)
        self.cli("align", "set", *NAMES)
        for entry in (CLI, CLI.parent / "skills/twiggle/scripts/twiggle.py"):
            output = subprocess.check_output([entry, "preflight", "--needs", PART], cwd=self.repo,
                                             env=self.env, text=True)
            self.assertIn("PYTHONPATH, PYENV_ROOT", output)
            self.assertNotIn(str(trap), output)

    def test_launched_host_and_resume_receive_only_approved_omissions(self):
        binary = self.repo.parent / "codex"
        binary.write_text("#!/bin/sh\n"
                          'test -z "${PYTHONPATH+x}${PYENV_ROOT+x}" && test "$PYENV_VERSION" = system || exit 2\n'
                          'exec python3 -EBS "$TWIGGLE_CLI" check "$TWIGGLE_SESSION"\n')
        binary.chmod(0o700)
        self.env["PATH"] = str(binary.parent) + os.pathsep + self.env["PATH"]
        self.cli("align", "set", *NAMES)
        first = self.cli("start", "codex", "attach", "--base", "HEAD", "--needs", PART,
                         "--once", "--prompt", "fixture", "--release-on-success")
        self.assertEqual(first["python_alignment"], NAMES)
        second = self.cli("start", "codex", "later", "--reserve-only")
        self.assertEqual(self.cli("resume", second["session"])["python_alignment"], NAMES)
        self.cli("release", second["session"])
        self.assertEqual(self.cli("status", "--json")["available"], 1)
