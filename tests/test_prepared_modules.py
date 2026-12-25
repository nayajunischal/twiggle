"""A node_modules recorded by `run --prepare` counts only while it is what setup left."""

import json
import os
import sys
from pathlib import Path

from test_twiggle import RepoCase

INSTALL = """
import os
from pathlib import Path
dep = Path('node_modules/dep')
dep.mkdir(parents=True, exist_ok=True)
(dep / 'index.js').write_text('original')
(dep / 'run.sh').write_text('run')
if not os.path.lexists('node_modules/app'):
    os.symlink('../README', 'node_modules/app')  # Like a workspace link: it leaves node_modules.
"""
CHANGED = {"node": "dependencies changed since setup"}


class PreparedModules(RepoCase):
    def prepare(self, task, *flags, code=INSTALL):
        self.cli("run", *(flags or ["--prepare"]), task["lease"], "--", sys.executable, "-c", code)

    def ready(self, name, *flags):
        task = self.acquire(name)
        self.prepare(task, *flags)
        self.assertEqual(self.cli("check", task["lease"])["matching_components"], ["node"])
        return task, Path(task["path"]) / "node_modules"

    def next(self, name, task, *args):
        self.cli("release", task["lease"])
        return self.acquire(name, *args)

    def slot(self, task):
        return json.loads((self.repo / ".git/twiggle/registry.json").read_text())["slots"][task["id"]]

    def test_an_edited_package_is_never_reported_ready_and_setup_restores_it(self):
        task, modules = self.ready("a")
        (modules / "dep/index.js").write_text("edited")
        self.cli("release", task["lease"])
        before = self.slot(task)
        plan = self.cli("preflight", "--needs", "node", "--json")
        self.assertEqual(plan["invalidated"], CHANGED)
        self.assertEqual(self.slot(task), before)  # The preview records nothing.
        second = self.acquire("b")
        self.assertEqual((second["id"], second["action"]), (task["id"], "reused"))
        self.assertEqual((second["components"], second["matching_components"]), ({"node": "stale"}, []))
        self.assertEqual(second["invalidated"], CHANGED)
        self.assertFalse(second["preparation_matches"])
        self.assertEqual((modules / "dep/index.js").read_text(), "edited")  # Never deleted for the user.
        self.cli("run", "--level", "test", second["lease"], "--", "true", error="verify required components first")
        self.prepare(second)
        self.assertEqual(self.cli("check", second["lease"])["matching_components"], ["node"])
        third = self.next("c", second)
        self.assertEqual((third["id"], third["matching_components"]), (task["id"], ["node"]))
        self.assertTrue(third["preparation_matches"])

    def test_every_kind_of_change_is_noticed(self):
        def edit_and_reset_time(modules):
            file = modules / "dep/index.js"
            times = file.stat()
            file.write_text("0riginal")  # Same size, and the old modification time.
            os.utime(file, ns=(times.st_atime_ns, times.st_mtime_ns))

        def relink(modules):
            (modules / "app").unlink()
            (modules / "app").symlink_to("../package.json")

        changes = {"add": lambda m: (m / "extra").mkdir(), "delete": lambda m: (m / "dep/run.sh").unlink(),
                   "mode": lambda m: (m / "dep/run.sh").chmod(0o755), "relink": relink,
                   "hidden edit": edit_and_reset_time}
        task, modules = self.ready("start", "--prepare-part", "node")
        for number, (name, change) in enumerate(changes.items()):
            with self.subTest(change=name):
                change(modules)
                task = self.next(f"after-{number}", task)
                self.assertEqual(task["invalidated"], CHANGED)
                self.prepare(task, "--prepare-part", "node")

    def test_tool_caches_and_shared_store_links_do_not_count_as_changes(self):
        store = self.repo.parent / "store"
        store.write_text("shared")
        task = self.acquire("a")
        self.prepare(task, code=INSTALL + f"os.link({str(store)!r}, 'node_modules/dep/shared.js')\n")
        modules = Path(task["path"]) / "node_modules"
        for cache in (".cache", ".vite", ".tmp", ".vite-temp"):
            (modules / cache).mkdir()
            (modules / cache / "result").write_text("from a test run")
        os.link(store, self.repo.parent / "another project")  # Moves the shared file's change time.
        second = self.next("b", task)
        self.assertEqual((second["matching_components"], second["invalidated"]), (["node"], {}))
        store.write_text("edited through another link")
        self.assertEqual(self.next("c", second)["invalidated"], CHANGED)

    def test_an_intact_workspace_is_preferred_and_a_full_pool_stays_usable(self):
        self.git("config", "twiggle.poolLimit", "2")
        (edited, modules), (intact, _) = self.ready("edited"), self.ready("intact")
        (modules / "dep/index.js").write_text("edited")
        self.cli("release", intact["lease"])
        self.cli("release", edited["lease"])
        self.age_slots(intact["id"])  # Otherwise the edited one ranks first.
        first, second = self.acquire("first"), self.acquire("second")
        self.assertEqual((first["id"], first["matching_components"]), (intact["id"], ["node"]))
        self.assertEqual((second["id"], second["invalidated"]), (edited["id"], CHANGED))

    def test_a_record_without_contents_needs_setup_again(self):
        task, _ = self.ready("a")
        file = self.repo / ".git/twiggle/registry.json"
        data = json.loads(file.read_text())
        del data["slots"][task["id"]]["components"]["node"]["tree"]
        file.write_text(json.dumps(data))
        second = self.next("b", task)
        self.assertEqual(second["invalidated"], {"node": "Node dependency contents unrecorded"})
        self.assertFalse(second["preparation_matches"])

    def test_only_the_edited_package_folder_needs_setup(self):
        for name in ("web", "desk"):
            (self.repo / "apps" / name).mkdir(parents=True)
            (self.repo / "apps" / name / "package.json").write_text("{}")
            (self.repo / "apps" / name / "package-lock.json").write_text("{}")
        self.git("add", ".")
        self.git("commit", "-qm", "two apps")
        task = self.acquire("a")
        for name in ("web", "desk"):
            self.cli("run", "--prepare-part", f"node:apps/{name}", task["lease"], "--", sys.executable, "-c",
                     f"from pathlib import Path; p = Path('apps/{name}/node_modules'); p.mkdir(); (p / 'x').touch()")
        (Path(task["path"]) / "apps/web/node_modules/x").write_text("edited")
        second = self.next("b", task)
        self.assertEqual(second["matching_components"], ["node:apps/desk"])
        self.assertEqual(second["invalidated"], {"node:apps/web": "dependencies changed since setup"})
