"""Mixed-repository allocation through the CLI, using real Git and local cache roots."""

import concurrent.futures
import os
import sys
from pathlib import Path

from test_twiggle import RepoCase


class Components(RepoCase):
    def setUp(self):
        super().setUp()
        (self.repo / ".gitignore").write_text("node_modules/\n.venv/\n")
        (self.repo / "pyproject.toml").write_text("[project]\n")
        (self.repo / "uv.lock").write_text("version = 1\n")
        (self.repo / ".tool-versions").write_text("python 3.13\n")
        self.git("add", ".")
        self.git("commit", "-qm", "mixed inputs")

    def prepare(self, task, part=None):
        flags = ["--prepare-part", part] if part else ["--prepare"]
        code = "from pathlib import Path\n"
        if part != "python":
            code += "Path('node_modules').mkdir(exist_ok=True)\n"
        if part != "node":
            code += "Path('.venv').mkdir(exist_ok=True)\nPath('.venv/pyvenv.cfg').touch()\n"
        self.cli("run", *flags, task["lease"], "--", sys.executable, "-c", code)

    def test_concurrent_assignments_preserve_specialists_and_full_stack(self):
        roles = {"ui": "node", "api": "python", "migrate": "python", "docs": "", "stack": "node,python"}
        first = {name: self.acquire(name) for name in roles}
        for role, task in first.items():
            if role != "docs":
                self.prepare(task, None if role == "stack" else roles[role])
            self.cli("release", task["lease"])

        def claim(role):
            flags = ["--needs", roles[role]] if roles[role] else ["--cold"]
            return self.cli("start", "codex", f"next-{role}", "--reserve-only", *flags)

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            second = dict(zip(roles, pool.map(claim, roles)))
        self.assertEqual({t["id"] for t in first.values()}, {t["id"] for t in second.values()})
        for role, task in second.items():
            self.assertEqual(",".join(task["matching_components"]), roles[role])
            self.assertEqual(task["preparation_matches"], role == "stack")
            self.cli("release", task["session"])

    def test_partial_match_refreshes_existing_tree_instead_of_expanding_a_specialist(self):
        mixed = self.acquire("full")
        api = self.acquire("api")
        ui = self.acquire("ui")
        root = Path(mixed["path"])
        (root / "package-lock.json").write_text('{"version":2}')
        self.git("commit", "-qam", "New lock", cwd=root)
        self.prepare(mixed)
        self.prepare(api, "python")
        self.prepare(ui, "node")
        for task in (mixed, api, ui):
            self.cli("release", task["lease"])
        self.age_slots(mixed["id"])
        selected = self.acquire("refresh", "--task", "Full stack preview")
        self.assertEqual(selected["matching_components"], ["python"])
        self.assertEqual(selected["id"], mixed["id"])
        self.cli("release", selected["lease"])
        self.age_slots(api["id"])
        self.assertEqual(self.acquire("api-only", "--task", "API test")["id"], api["id"])

    def test_independent_inputs_and_shared_toolchain_invalidate_only_relevant_marks(self):
        task = self.acquire("mixed", "--needs", "python,node")
        self.prepare(task)
        root = Path(task["path"])
        lock = root / "package-lock.json"
        lock.write_text('{"version":2}')
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], ["python"])
        self.git("commit", "-qam", "Bump npm lock", cwd=root)
        self.cli("release", task["lease"])
        next_task = self.acquire("python-only", "--needs", "python", "--base", "mixed")
        self.assertEqual(next_task["id"], task["id"])
        self.assertFalse(next_task["preparation_matches"])
        self.assertEqual(next_task["matching_components"], ["python"])
        self.prepare(next_task, "node")
        partial = self.cli("check", next_task["lease"])
        self.assertEqual(partial["matching_components"], ["node", "python"])
        self.assertFalse(partial["preparation_matches"])
        (root / ".tool-versions").write_text("python 3.14\n")
        self.assertEqual(self.cli("check", next_task["lease"])["matching_components"], [])

    def test_failed_or_missing_component_does_not_erase_independent_success(self):
        task = self.acquire("mixed")
        self.prepare(task)
        lease = task["lease"]
        self.cli("run", "--prepare-part", "python", lease, "--", sys.executable, "-c",
                 "raise SystemExit('failed sync')", error="failed sync")
        state = self.cli("check", lease)
        self.assertEqual(state["matching_components"], ["node"])
        self.assertFalse(state["preparation_matches"])
        root = Path(task["path"])
        (root / ".venv/pyvenv.cfg").unlink()
        self.cli("run", "--prepare-part", "python", lease, "--", "true", error="cannot verify")
        (root / ".venv/pyvenv.cfg").touch()
        self.assertEqual(self.cli("check", lease)["matching_components"], ["node"])
        self.env["npm_config_omit"] = "dev"
        self.assertEqual(self.cli("check", lease)["matching_components"], [])

    def test_replaced_or_linked_cache_does_not_match(self):
        task = self.acquire("replaced")
        self.prepare(task)
        root = Path(task["path"])
        (root / "node_modules").rename(root / "old")
        (root / "node_modules").mkdir()
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], ["python"])
        (root / ".venv").rename(root / "env-backup")
        (root / ".venv").symlink_to("env-backup", target_is_directory=True)
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], [])
        self.cli("run", "--prepare-part", "python", task["lease"], "--", "true", error="cannot verify")

    def test_python_slot_with_egg_info_is_exclusive_then_reused(self):
        (self.repo / ".gitignore").write_text(".venv/\n*.egg-info/\n")
        self.git("commit", "-qam", "ignore generated Python metadata")
        first = self.acquire("install", "--needs", "python")
        self.prepare(first, "python")
        root = Path(first["path"])
        metadata = root / "src/widget_core.egg-info"
        metadata.mkdir(parents=True)
        for name in ("PKG-INFO", "SOURCES.txt", "dependency_links.txt", "top_level.txt",
                     "entry_points.txt", "requires.txt"):
            (metadata / name).write_text("generated")
        files = [root / ".venv", *metadata.iterdir()]
        original = [file.stat().st_ino for file in files]
        concurrent = self.acquire("while-held", "--needs", "python")
        self.assertNotEqual(concurrent["id"], first["id"])
        self.assertEqual(concurrent["matching_components"], [])
        self.cli("release", concurrent["lease"])
        self.cli("release", first["lease"])
        next_task = self.acquire("after-release", "--needs", "python")
        self.assertEqual(next_task["id"], first["id"])
        self.assertEqual(next_task["matching_components"], ["python"])
        self.assertFalse(next_task["preparation_matches"])
        self.assertEqual([file.stat().st_ino for file in files], original)
        self.cli("release", next_task["lease"])

    def test_egg_info_requires_ignored_plain_metadata_and_never_grants_removal(self):
        task = self.acquire("metadata")
        path = Path(task["path"])
        metadata = path / "widget.egg-info"
        metadata.mkdir()
        (metadata / "PKG-INFO").touch()
        sources = metadata / "SOURCES.txt"
        sources.touch()
        self.cli("release", task["lease"], error="untracked changes")
        (path / ".gitignore").write_text("*.egg-info\n")
        self.git("commit", "-qam", "ignore metadata", cwd=path)
        moved = self.repo.parent / "metadata"
        metadata.rename(moved)
        metadata.symlink_to(moved, target_is_directory=True)
        self.cli("release", task["lease"], error="widget.egg-info")
        metadata.unlink()
        moved.rename(metadata)
        outside = self.repo.parent / "outside"
        outside.write_text("keep")
        sources.unlink()
        self.cli("release", task["lease"], error="widget.egg-info")
        sources.symlink_to(outside)
        self.cli("release", task["lease"], error="widget.egg-info")
        sources.unlink()
        os.link(outside, sources)
        self.cli("release", task["lease"], error="widget.egg-info")
        sources.unlink()
        sources.mkdir()
        self.cli("release", task["lease"], error="widget.egg-info")
        sources.rmdir()
        sources.touch()
        extra = metadata / ".env"
        extra.touch()
        self.cli("release", task["lease"], error="widget.egg-info")
        extra.unlink()
        self.cli("release", task["lease"])
        self.cli("gc", "--remove", task["id"], error="ignored files")
        self.assertTrue(sources.exists())
        self.assertEqual(outside.read_text(), "keep")
        extra.touch()
        self.assertEqual(self.cli("status", "--json")["available"], 0)

    def test_unknown_and_contradictory_requests_do_not_acquire(self):
        self.cli("start", "claude", "wrong", "--reserve-only", "--needs", "typo", error="expected node")
        self.cli("acquire", "wrong", "--owner", "test", "--cold", "--needs", "node", error="not allowed")
        self.assertFalse((self.repo / ".git/twiggle").exists())
