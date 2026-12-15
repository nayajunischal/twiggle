"""Real pool decisions, including cold fallbacks and invalidated setup records."""

import json
import subprocess
import sys
from pathlib import Path

from test_twiggle import CLI, RepoCase


class Selection(RepoCase):
    def setUp(self):
        super().setUp()
        (self.repo / ".gitignore").write_text("node_modules/\n.venv/\n.env\n")
        (self.repo / "pyproject.toml").write_text("[project]\n")
        self.git("add", ".")
        self.git("commit", "-qm", "mixed project")

    def prepare(self, branch, *parts):
        task = self.acquire(branch, "--fresh")
        flags = ["--prepare-part", *parts] if parts else ["--prepare"]
        setup = "from pathlib import Path\n"
        if "python" not in parts:
            setup += "Path('node_modules').mkdir()\n"
        if "node" not in parts:
            setup += "import venv; venv.EnvBuilder(symlinks=True).create('.venv')\n"
        self.cli("run", *flags, task["lease"], "--", sys.executable, "-c", setup)
        self.cli("release", task["lease"])
        return task

    def test_unqualified_chat_prefers_partial_match_over_newer_empty_slot(self):
        self.cli("enable")
        warm = self.prepare("private-branch", "python")
        cold = self.acquire("empty", "--fresh")
        self.cli("release", cold["lease"])
        self.age_slots(warm["id"])
        task = self.cli("work", "codex", "task/preview", "--compact", "--explain")
        self.assertEqual(task["id"], warm["id"])
        selection = task["selection"]
        self.assertEqual(selection["reason"], "more matching components")
        self.assertEqual(selection["candidates"][warm["id"]]["matching_components"], ["python"])
        self.assertEqual(selection["candidates"][cold["id"]]["comparison"],
                         {"winner": warm["id"], "criterion": "more matching components"})
        self.assertFalse(self.cli("check", task["lease"])["preparation_matches"])
        for text in ("private-branch", warm["path"], warm["lease"], task["lease"]):
            self.assertNotIn(text, json.dumps(selection))
        self.cli("release", task["lease"])
        self.assertNotIn("selection", self.cli("work", "codex", "task/next", "--compact"))

    def test_no_python_hit_distinguishes_project_stamp_and_context_review(self):
        project = self.acquire("project")
        self.cli("run", "--prepare", project["lease"], "--", "true")
        self.cli("release", project["lease"])
        empty = self.acquire("empty", "--fresh")
        self.cli("release", empty["lease"])
        python = self.prepare("backend", "python")
        self.env["UV_PYTHON"] = "private-python-setting"
        flags = ["preflight", "--needs", "python"]
        result = self.cli(*flags, "--json")
        self.assertEqual(result["decision"], "review")
        self.assertEqual(result["setup_required"], [])
        self.assertEqual(result["review_required"], ["python"])
        self.assertEqual(result["matching_components"], [])
        choice = result["workspace"]
        self.assertEqual(choice["unmatched_components"], ["python"])
        self.assertEqual(choice["unavailable_components"], ["python"])
        self.assertEqual(choice["id"], python["id"])
        rows = choice["candidates"]
        self.assertEqual(rows[python["id"]]["components"]["python"], "revalidation_required")
        self.assertEqual(rows[empty["id"]]["components"]["python"], "missing")
        self.assertTrue(rows[project["id"]]["preparation_matches"])
        self.assertEqual(rows[project["id"]]["components"]["python"], "unrecorded")
        text = subprocess.check_output([CLI, *flags, "--explain"], cwd=self.repo, env=self.env, text=True)
        self.assertIn(f"not selected; {python['id']} ranked higher:", text)
        self.assertIn("revalidation required (tool context changed)", text)
        self.assertIn("uv settings", text)
        self.assertIn("No eligible match for python", text)
        self.assertNotIn("private-python-setting", text + json.dumps(result))
        selected = self.acquire("inspect", "--needs", "python", "--explain")
        self.assertEqual(selected["selection"]["candidates"], rows)
        self.assertEqual(self.cli("check", selected["lease"])["invalidated"], result["invalidated"])

    def test_conflicting_project_stamps_explain_actual_tie_break(self):
        first, second = self.prepare("first"), self.prepare("second")
        self.age_slots(first["id"])
        choice = self.cli("preflight", "--json")["workspace"]
        self.assertEqual(choice["id"], second["id"])
        loser = choice["candidates"][first["id"]]
        self.assertTrue(loser["preparation_matches"])
        self.assertEqual(loser["comparison"], {"winner": second["id"], "criterion": "more recently used"})
        self.age_slots(second["id"])
        self.assertEqual(self.cli("preflight", "--json")["workspace"]["reason"], "slot ID tie-break")

    def test_changed_setup_loses_to_older_verified_component(self):
        partial = self.prepare("partial", "python")
        full = self.prepare("full")
        self.age_slots(partial["id"])
        self.env["npm_config_omit"] = "private-setting"
        selected = self.acquire("preview", "--explain")
        self.assertEqual(selected["id"], partial["id"])
        candidate = selected["selection"]["candidates"][full["id"]]
        self.assertEqual(candidate["invalidated"], {"node": "tool context changed"})
        self.assertNotIn("private-setting", json.dumps(selected))
        self.cli("release", selected["lease"])
        del self.env["npm_config_omit"]
        (Path(full["path"]) / ".venv/pyvenv.cfg").unlink()
        (self.repo / "package-lock.json").write_text('{"version":2}')
        self.git("commit", "-qam", "change node inputs")
        task = self.acquire("another", "--explain")
        self.assertEqual(task["id"], partial["id"])
        candidate = task["selection"]["candidates"][full["id"]]
        self.assertFalse(candidate["preparation_matches"])
        self.assertEqual(candidate["invalidated"], {
            "node": "inputs changed", "python": "dependency directory missing or changed"})

    def test_explicit_specialist_preserves_mixed_slot_and_reports_remaining_work(self):
        api = self.prepare("api", "python")
        both = self.prepare("both")
        self.age_slots(api["id"])
        one = self.cli("start", "claude", "api-test", "--reserve-only", "--explain", "--needs", "python")
        self.assertEqual(one["id"], api["id"])
        self.assertEqual(one["selection"]["reason"], "fewer unrelated components")
        two = self.acquire("preview", "--explain", "--task", "full stack preview")
        self.assertEqual(two["id"], both["id"])
        self.assertEqual(two["selection"]["candidates"][api["id"]], {"reason": "reserved"})
        self.cli("release", one["session"])
        fallback = self.acquire("preview-b", "--needs", "node,python", "--explain")
        self.assertEqual(fallback["id"], api["id"])
        self.assertEqual(fallback["selection"]["unmatched_components"], ["node"])
        self.assertNotIn("candidates", (self.repo / ".git/twiggle/registry.json").read_text())

    def test_explicit_policies_and_checkout_rejection_survive_retries(self):
        warm = self.prepare("full")
        docs = self.acquire("notes", "--cold", "--explain")
        self.assertEqual(docs["selection"]["reason"], "preserve prepared slots")
        self.assertEqual(docs["action"], "created")
        self.cli("release", docs["lease"])
        (Path(warm["path"]) / ".env").write_text("hidden")
        task = self.acquire("next", "--explain", "--needs", "node")
        self.assertEqual(task["id"], docs["id"])
        self.assertEqual(task["selection"]["candidates"][warm["id"]]["reason"], "checkout needs review")
        self.assertNotIn(".env", json.dumps(task["selection"]))
        fresh = self.acquire("new", "--explain", "--fresh")
        self.assertEqual(fresh["selection"]["reason"], "fresh workspace requested")
        self.assertEqual(fresh["selection"]["id"], fresh["id"])
