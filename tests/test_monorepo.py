"""Independent install roots in one clone, exercised through the public CLI."""

import json
import sys
from pathlib import Path

from test_twiggle import RepoCase


class Monorepo(RepoCase):
    def setUp(self):
        super().setUp()
        (self.repo / ".gitignore").write_text("node_modules/\n.venv/\n")
        for name in ("apps/web", "apps/web-admin", "tools"):
            folder = self.repo / name
            folder.mkdir(parents=True)
            (folder / "package.json").write_text('{"scripts":{"build":"secret command"}}')
            (folder / "package-lock.json").write_text("{}")
        (self.repo / "apps/.node-version").write_text("22\n")
        api = self.repo / "services/api"
        api.mkdir(parents=True)
        (api / "pyproject.toml").write_text("[project]\n")
        (api / "uv.lock").write_text("version = 1\n")
        (self.repo / "tools/packages/widget").mkdir(parents=True)
        (self.repo / "tools/packages/widget/package.json").write_text("{}")
        self.git("add", ".")
        self.git("commit", "-qm", "Nested apps and a workspace")

    def test_scope_matching_across_revisions_and_uncommitted_edits(self):
        names = ["node:apps/web", "node:apps/web-admin", "node:tools", "python:services/api"]
        task = self.acquire("before", "--needs", ",".join(names))
        lease, root = task["lease"], Path(task["path"])
        for name in names:
            path = name.split(":")[1]
            code = (f"from pathlib import Path; Path('{path}/node_modules').mkdir()" if name.startswith("node")
                    else "from pathlib import Path; p=Path('services/api/.venv'); p.mkdir(); (p/'pyvenv.cfg').touch()")
            self.cli("run", "--prepare-part", name, lease, "--", sys.executable, "-c", code)
        self.assertEqual(self.cli("check", lease)["matching_components"], names)
        (root / "apps/web/package-lock.json").write_text('{"lockfileVersion":3}')
        self.assertEqual(self.cli("check", lease)["matching_components"], names[1:])
        self.git("commit", "-qam", "Change only web", cwd=root)
        self.cli("release", lease)
        task = self.acquire("next", "--base", "before", "--needs", "node:apps/web-admin")
        self.assertEqual(task["path"], str(root))
        self.assertEqual(task["matching_components"], names[1:])
        self.assertFalse(task["preparation_matches"])
        (root / "apps/.node-version").write_text("24\n")
        (root / "tools/packages/widget/package.json").write_text('{"version":"2.0.0"}')
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], names[-1:])
        (root / ".tool-versions").write_text("python 3.14\n")
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], [])

    def test_task_hints_choose_locked_ancestors_without_sibling_prefix_matches(self):
        plan = self.cli("plan", "Full stack: ./apps/web-admin/src/table.tsx and services/api/orders.py")
        self.assertEqual(plan["needs"], ["node:apps/web-admin", "python:services/api"])
        task = self.acquire("workspace", "--task", "npm test tools/packages/widget")
        self.assertEqual(task["requested_components"], ["node:tools"])
        self.assertEqual(self.cli("plan", "Update README in apps/web")["needs"], [])
        self.assertEqual(self.cli("plan", "Test Python")["needs"], [])

    def test_failed_setup_invalidates_overlapping_marks_only(self):
        task = self.acquire("overlap")
        lease = task["lease"]
        self.cli("run", "--prepare", lease, "--", sys.executable, "-c",
                 "from pathlib import Path; [Path(folder, 'node_modules').mkdir() "
                 "for folder in ['.', 'apps/web', 'tools']]")
        self.assertTrue(self.cli("check", lease)["preparation_matches"])
        self.cli("run", "--prepare-part", "node:apps/web", lease, "--", sys.executable, "-c",
                 "raise SystemExit('failed install')", error="failed install")
        report = self.cli("check", lease)
        self.assertEqual(report["matching_components"], ["node:tools"])
        self.assertFalse(report["preparation_matches"])

    def test_sibling_can_prepare_while_another_app_has_uncommitted_inputs(self):
        task = self.acquire("parallel")
        root = Path(task["path"])
        (root / "apps/web/package-lock.json").write_text('{"modified":true}')
        self.cli("run", "--prepare-part", "node:apps/web-admin", task["lease"], "--",
                 "mkdir", "apps/web-admin/node_modules")
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], ["node:apps/web-admin"])
        for flags in (["--prepare"], ["--prepare-part", "node:apps/web"]):
            self.cli("run", *flags, task["lease"], "--", "true", error="requires committed")
        self.cli("run", "--prepare-part", "node:apps/web-admin", task["lease"], "--", sys.executable, "-c",
                 "open('apps/.node-version','w').write('24')", error="inputs changed")
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], [])

    def test_only_real_locked_roots_and_unlinked_dependency_directories(self):
        for bad in ("node:/apps/web", "node:apps/../tools", "node:apps//web", "python:.", "node:.git/config"):
            self.acquire_invalid(bad, "expected node")
        self.acquire_invalid("node:tools/packages/widget", "no recognized setup")
        task = self.acquire("links", "--needs", "node:apps/web")
        external = self.repo.parent / "outside"
        external.mkdir()
        (Path(task["path"]) / "apps/web/node_modules").symlink_to(external, target_is_directory=True)
        self.cli("run", "--prepare-part", "node:apps/web", task["lease"], "--", sys.executable, "-c",
                 "open('apps/web/node_modules/written', 'w').close()", error="cannot verify")
        self.assertFalse((external / "written").exists())

    def acquire_invalid(self, part, reason):
        self.cli("acquire", "invalid", "--owner", "test", "--needs", part, error=reason)
        self.assertFalse((self.repo / ".git/twiggle").exists())

    def test_batch_discovery_reads_committed_blobs_and_skips_broken_json(self):
        for folder, content in (("bad", "{"), ("multi\nline", '{"scripts":{"test":"é"}}'),
                                ("z-last", '{"scripts":{"check:ci":"unused"}}')):
            (self.repo / folder).mkdir()
            (self.repo / folder / "package.json").write_text(content)
        self.git("add", ".")
        self.git("commit", "-qm", "Unusual manifests")
        (self.repo / "apps/web/package.json").write_text('{"scripts":{"start":"edited"}}')
        profile = self.cli("inspect")["profile"]
        self.assertEqual(profile["scripts"]["apps/web/package.json"], ["build"])
        self.assertEqual(profile["scripts"]["bad/package.json"], [])
        self.assertEqual(profile["scripts"]["multi\nline/package.json"], ["test"])
        self.assertEqual(profile["scripts"]["z-last/package.json"], ["check:ci"])
        self.assertNotIn("secret command", json.dumps(profile))
        self.assertNotIn("_packages", profile)
