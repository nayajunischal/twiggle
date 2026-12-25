"""Cross-chat Python reuse with actual interpreters and no package downloads."""

import json
import os
import shutil
import sys
import uuid
from pathlib import Path

from test_twiggle import RepoCase


class PythonReuse(RepoCase):
    def setUp(self):
        super().setUp()
        for name in ("OPENCODE_SESSION_ID", "CODEX_THREAD_ID", "TWIGGLE_SESSION", "UV_NO_PROGRESS",
                     "PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE", "PIP_PROGRESS_BAR"):
            self.env.pop(name, None)
        self.env["CLAUDE_CODE_SESSION_ID"] = str(uuid.uuid4())
        (self.repo / ".gitignore").write_text("node_modules/\n.venv/\n")
        (self.repo / "pyproject.toml").write_text("[project]\n")
        (self.repo / "uv.lock").write_text("version = 1\n")
        self.git("add", ".")
        self.git("commit", "-qm", "mixed inputs")
        self.cli("enable")
        self.registry = self.repo / ".git/twiggle/registry.json"

    def prepare(self, scope=""):
        self.key = "python:" + scope if scope else "python"
        task = self.cli("work", "claude", "prepare", "--needs", self.key, "--compact")
        self.root = Path(task["path"])
        self.venv = self.root / scope / ".venv"
        self.cli("run", "--prepare-part", self.key, task["lease"], "--", sys.executable,
                 "-m", "venv", "--without-pip", str(self.venv.relative_to(self.root)))
        self.assertEqual(self.cli("check", task["lease"])["python_checks"][self.key]["status"], "exact")
        self.cli("release", task["lease"])
        del self.env["CLAUDE_CODE_SESSION_ID"]
        self.env["CODEX_THREAD_ID"] = str(uuid.uuid4())
        return task

    def preview(self):
        return self.cli("preflight", "--needs", self.key, "--json")

    def test_only_cosmetic_changes_revalidate_and_reuse_a_real_scoped_environment(self):
        api = self.repo / "services/api"
        api.mkdir(parents=True)
        for name in ("pyproject.toml", "uv.lock"):
            (api / name).touch()
        self.git("add", ".")
        self.git("commit", "-qm", "scoped")
        first = self.prepare("services/api")
        marker = self.venv / "pyvenv.cfg"
        identity = marker.stat()
        self.env.update(PYTHONUNBUFFERED="1", UV_NO_PROGRESS="1", PIP_PROGRESS_BAR="off")
        before = self.registry.read_bytes()
        report = self.preview()
        self.assertEqual(report["decision"], "ready")
        self.assertEqual(report["python_checks"][self.key]["status"], "revalidated")
        self.assertEqual(self.registry.read_bytes(), before)
        second = self.cli("work", "codex", "reuse", "--needs", self.key, "--compact", "--explain")
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(second["selection"]["candidates"], report["workspace"]["candidates"])
        lease = second["lease"]
        self.assertEqual(self.cli("check", lease)["matching_components"], [self.key])
        self.assertEqual(self.cli("preflight", "--lease", lease, "--json")["python_checks"], report["python_checks"])
        self.assertEqual(self.cli("run", lease, "--", "services/api/.venv/bin/python", "-I", "-c",
                                  "import sys; print(int(sys.prefix != sys.base_prefix))"), 1)
        self.assertEqual((marker.stat().st_ino, marker.stat().st_mtime_ns), (identity.st_ino, identity.st_mtime_ns))
        self.cli("release", lease)
        (api / "uv.lock").write_text("version = 2\n")
        self.git("commit", "-qam", "changed dependencies")
        self.assertEqual(self.preview()["invalidated"], {self.key: "inputs changed"})

    def test_meaningful_and_unknown_settings_block_reuse_without_disclosing_values(self):
        self.env["PIP_INDEX_URL"] = "private-original"
        task = self.prepare()
        original = self.env.copy()
        for name, category in (("UV_PYTHON", "uv settings"), ("PYTHONPATH", "Python settings"),
                               ("VIRTUAL_ENV", "activation"), ("PIP_INDEX_URL", "pip settings"),
                               ("PYENV_VERSION", "pyenv settings"), ("UV_UNKNOWN", "uv settings")):
            with self.subTest(name=name):
                self.env = dict(original, PYTHONDONTWRITEBYTECODE="1", **{name: "private-replacement"})
                report = self.preview()
                self.assertEqual(report["decision"], "review")
                self.assertEqual(report["workspace"]["unmatched_components"], ["python"])
                self.assertIn(category, report["python_checks"]["python"]["changes"])
                for secret in ("private-replacement", "private-original", task["lease"], task["path"], name):
                    self.assertNotIn(secret, json.dumps(report))
        self.assertNotIn("private-original", self.registry.read_text())

    def test_never_executes_replaced_interpreter_or_accepts_damaged_venv(self):
        task = self.prepare()
        self.env["PYTHONUNBUFFERED"] = "1"
        sentinel = self.repo.parent / "ran"
        self.env["SENTINEL"] = str(sentinel)
        python = self.venv / "bin/python"
        saved = python.with_name("original")
        python.rename(saved)
        # A changed environment is not handed over at all...
        report = self.preview()
        self.assertEqual(report["components"]["python"], "missing")
        self.assertIn("checkout needs review", json.dumps(report["workspace"]))
        # ...and one recorded before contents were compared still never counts.
        data = json.loads(self.registry.read_bytes())
        del data["slots"][task["id"]]["components"]["python"]["tree"]
        self.registry.write_text(json.dumps(data))
        self.assertEqual(self.preview()["components"]["python"], "stale")
        python.write_text('#!/bin/sh\ntouch "$SENTINEL"\n')
        python.chmod(0o755)
        result = self.preview()
        self.assertEqual(result["python_checks"]["python"]["changes"], ["interpreter"])
        self.assertEqual(result["setup_required"], ["python"])
        self.assertFalse(sentinel.exists())
        python.unlink()
        saved.rename(python)
        cfg = self.venv / "pyvenv.cfg"
        original = cfg.read_bytes()
        cfg.write_bytes(original + b"prompt = changed\n")
        self.assertIn("configuration", self.preview()["python_checks"]["python"]["changes"])
        cfg.write_bytes(original)
        packages = next(self.venv.glob("lib/python*/site-packages"))
        packages.rename(packages.with_name("old"))
        self.assertEqual(self.preview()["components"]["python"], "stale")
        packages.mkdir()
        self.assertEqual(self.preview()["python_checks"]["python"]["changes"], ["site-packages"])

    def test_an_environment_changed_after_setup_is_never_handed_over(self):
        first = self.prepare()
        packages = next(self.venv.glob("lib/python*/site-packages"))
        # Any run may write bytecode caches: they never block reuse.
        (packages / "__pycache__").mkdir()
        (packages / "__pycache__/cached.cpython.pyc").write_bytes(b"cache")
        task = self.cli("work", "codex", "cached", "--needs", self.key, "--compact")
        self.assertEqual(task["id"], first["id"])
        self.cli("release", task["lease"])
        self.env["CODEX_THREAD_ID"] = str(uuid.uuid4())
        # What a previous lease could leave behind: code every later run imports.
        (packages / "planted.pth").write_text("import os\n")
        task = self.cli("work", "codex", "planted", "--needs", self.key, "--compact")
        self.assertNotEqual(task["id"], first["id"])
        self.cli("release", task["lease"])
        self.env["CODEX_THREAD_ID"] = str(uuid.uuid4())
        (packages / "planted.pth").unlink()
        script = self.venv / "bin/activate"
        script.write_text(script.read_text() + "# changed\n")
        task = self.cli("work", "codex", "edited", "--needs", self.key, "--compact")
        self.assertNotEqual(task["id"], first["id"])
        self.cli("release", task["lease"])
        self.env["CODEX_THREAD_ID"] = str(uuid.uuid4())
        # Deleting the environment leaves nothing to check.
        shutil.rmtree(self.venv)
        task = self.cli("work", "codex", "deleted", "--needs", self.key, "--compact")
        self.assertEqual(task["id"], first["id"])
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], [])

    def test_another_project_using_the_same_uv_cache_is_not_a_change(self):
        cached = self.repo.parent / "cached.py"
        cached.write_text("shared = 1\n")
        (self.repo / "setup_env.py").write_text(
            "import glob, os, sys, venv\n"
            "venv.EnvBuilder(symlinks=True).create('.venv')\n"
            "os.link(sys.argv[1], glob.glob('.venv/lib/python*/site-packages')[0] + '/shared.py')\n")
        self.git("add", ".")
        self.git("commit", "-qm", "setup script")
        first = self.cli("work", "claude", "prepare", "--needs", "python", "--compact")
        self.cli("run", "--prepare-part", "python", first["lease"], "--", sys.executable, "setup_env.py", str(cached))
        self.cli("release", first["lease"])
        os.link(cached, self.repo.parent / "installed elsewhere.py")  # Moves the shared file's change time.
        task = self.cli("work", "claude", "next", "--needs", "python", "--compact")
        self.assertEqual(task["id"], first["id"])
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], ["python"])
        self.cli("release", task["lease"])
        cached.write_text("shared = 2\n")  # A real edit still counts, whichever link it came through.
        self.assertNotEqual(self.cli("work", "claude", "edited", "--needs", "python", "--compact")["id"], first["id"])

    def test_an_intact_mark_from_before_contents_stamps_never_counts_until_adopted(self):
        first = self.prepare()
        data = json.loads(self.registry.read_bytes())
        del data["slots"][first["id"]]["components"]["python"]["tree"]  # As the previous version recorded it.
        self.registry.write_text(json.dumps(data))
        report = self.preview()
        self.assertEqual(report["python_checks"]["python"]["status"], "exact")
        self.assertEqual(report["invalidated"], {"python": "Python environment contents unrecorded"})
        self.assertEqual(report["setup_required"], ["python"])
        task = self.cli("work", "codex", "upgraded", "--needs", self.key, "--compact")
        self.assertEqual(task["id"], first["id"])
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], [])
        (self.root / "verify.py").write_text("import sys\nassert sys.prefix != sys.base_prefix\n")
        self.cli("adopt", "python", task["lease"], "--", "verify.py")
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], ["python"])
        self.cli("adopt", "python", task["lease"], "--", "verify.py", error="legacy Python record")

    def test_tool_replaced_in_place_is_not_waived(self):
        tools = self.repo.parent / "tools"
        tools.mkdir()
        uv = tools / "uv"
        uv.write_text('#!/bin/sh\ntouch "$SENTINEL"\n')
        uv.chmod(0o755)
        sentinel = tools / "ran"
        self.env.update(PATH=str(tools) + os.pathsep + self.env["PATH"], SENTINEL=str(sentinel))
        self.prepare()
        uv.write_text(uv.read_text() + "exit 1\n")
        self.assertEqual(self.preview()["python_checks"]["python"]["changes"], ["uv"])
        self.assertFalse(sentinel.exists())

    def test_legacy_context_is_exact_only_without_mutating_the_mark(self):
        task = self.prepare()
        data = json.loads(self.registry.read_bytes())
        mark = data["slots"][task["id"]]["components"]["python"]
        del mark["venv"], mark["python_context"], mark["tree"]
        self.registry.write_text(json.dumps(data))
        self.assertEqual(self.preview()["python_checks"]["python"]["status"], "legacy_exact")
        self.env["PYTHONUNBUFFERED"] = "1"
        before = self.registry.read_bytes()
        report = self.preview()
        self.assertEqual(report["decision"], "review")
        self.assertEqual(report["python_checks"]["python"]["changes"], ["legacy context unavailable"])
        self.assertEqual(self.registry.read_bytes(), before)

    def test_incomplete_and_nonisolated_environments_do_not_get_automatic_revalidation(self):
        lease = self.acquire("inspect", "--needs", "python")["lease"]
        self.cli("run", "--prepare-part", "python", lease, "--", sys.executable, "-c",
                 "from pathlib import Path; Path('.venv').mkdir(); Path('.venv/pyvenv.cfg').touch()",
                 error="cannot verify the interpreter")
        self.assertEqual(self.cli("check", lease)["matching_components"], [])
        self.cli("run", "--prepare-part", "python", lease, "--", sys.executable,
                 "-m", "venv", "--without-pip", "--system-site-packages", ".venv")
        self.env["PYTHONUNBUFFERED"] = "1"
        report = self.cli("preflight", "--lease", lease, "--json")
        self.assertEqual(report["review_required"], ["python"])
        self.assertEqual(report["matching_components"], [])
        self.assertEqual(self.cli("preflight", "--lease", lease, "--cold", "--json")["python_checks"], {})
