"""Repositories and moments the everyday tests don't have: submodules, sparse and
unnormalized checkouts, handoffs cut short, and work that ends while Twiggle tidies up."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_interrupted
from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import components
import discovery
import python_env
import snapshots
import sync_managers

FAIL = "#!/bin/sh\nexit 1\n"


class Unusual(RepoCase):
    hook, slots, recover = (getattr(test_interrupted.Interrupted, name) for name in ("hook", "slots", "recover"))

    def setUp(self):
        super().setUp()
        for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "TWIGGLE_SESSION"):
            self.env.pop(name, None)
        self.registry = self.repo / ".git/twiggle/registry.json"
        # Local submodules need this since Git 2.38.1.
        self.env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="protocol.file.allow", GIT_CONFIG_VALUE_0="always")

    def commit(self, message, cwd=None):
        self.git("add", "-A", cwd=cwd)
        self.git("commit", "-qm", message, cwd=cwd)
        return self.git("rev-parse", "HEAD", cwd=cwd)

    def submodule(self):
        lib = self.repo.parent / "lib"
        shutil.copytree(self.seed, lib)
        self.git("submodule", "--quiet", "add", str(lib), "lib")
        self.commit("add lib")
        (lib / "new").write_text("newer")
        return self.commit("newer lib", cwd=lib)

    def test_a_first_checkout_does_not_recurse_into_submodules(self):
        self.submodule()
        self.git("config", "submodule.recurse", "true")
        self.assertEqual(self.acquire("task")["action"], "created")

    def test_a_workspace_with_submodules_at_another_commit_is_passed_over(self):
        newer = self.submodule()
        first = self.acquire("one", "--cold")
        lib = Path(first["path"]) / "lib"
        self.git("submodule", "--quiet", "update", "--init", cwd=first["path"])
        self.git("fetch", "-q", cwd=lib)
        self.git("checkout", "-q", newer, cwd=lib)
        self.git("commit", "-qam", "bump", cwd=first["path"])
        self.cli("release", first["lease"])
        second = self.acquire("two", "--cold")
        self.assertNotEqual(second["id"], first["id"])
        self.assertFalse([slot for slot in self.slots().values() if slot.get("pending")])
        # A task that starts from the same submodule commit can still have it.
        self.assertEqual(self.acquire("three", "--cold", "--base", "one")["id"], first["id"])

    def test_a_workspace_with_submodules_is_removed_only_when_nothing_would_be_lost(self):
        self.submodule()
        task = self.acquire("one", "--cold")
        lib = Path(task["path"]) / "lib"
        self.git("submodule", "--quiet", "update", "--init", cwd=task["path"])
        (lib / "new").write_text("only here")
        mine = self.commit("only here", cwd=lib)
        self.git("commit", "-qam", "bump", cwd=task["path"])
        self.cli("release", task["lease"])
        self.cli("gc", "--remove", task["id"], error=f"'lib' has work that is not on its remote ({mine[:7]})")
        self.git("push", "-q", "origin", "HEAD:refs/heads/mine", cwd=lib)
        exclude = self.git("rev-parse", "--path-format=absolute", "--git-path", "info/exclude", cwd=lib)
        Path(exclude).write_text("notes\n")
        (lib / "notes").write_text("only here")
        self.cli("gc", "--remove", task["id"], error="'lib' has files that need review before removal: 'notes'")
        (lib / "notes").unlink()
        self.assertEqual(self.cli("gc", "--remove", task["id"])["action"], "removed")
        self.assertFalse(Path(task["path"]).exists())
        self.assertEqual(self.slots(), {})

    def test_a_workspace_whose_submodule_was_deinitialized_can_be_removed(self):
        self.submodule()
        task = self.acquire("one", "--cold")
        self.git("submodule", "--quiet", "update", "--init", cwd=task["path"])
        self.git("submodule", "--quiet", "deinit", "lib", cwd=task["path"])
        self.cli("release", task["lease"])
        self.assertEqual(self.cli("gc", "--remove", task["id"])["action"], "removed")

    def test_one_workspace_with_a_leftover_head_lock_does_not_block_the_rest(self):
        first = self.acquire("one", "--cold")
        self.cli("release", first["lease"])
        lock = self.repo / ".git/worktrees" / first["id"] / "HEAD.lock"
        lock.touch()
        self.assertEqual(self.cli("status", "--json")["available"], 0)
        second = self.acquire("two", "--cold")
        self.assertNotEqual(second["id"], first["id"])
        lock.unlink()
        self.assertEqual(self.acquire("three", "--cold")["id"], first["id"])

    def test_hooks_husky_generates_do_not_block_release_unless_changed(self):
        (self.repo / ".gitignore").write_text("node_modules/\n")
        self.commit("ignore installs")
        for shim in ('. "${0%/*}/h"', '. "$(dirname "$0")/h"'):  # 9.0 and 9.1.
            with self.subTest(shim):
                task = self.acquire(f"task-{len(shim)}", "--cold")
                root = Path(task["path"])
                hooks, package = root / ".husky/_", root / "node_modules/husky/husky"
                for folder in (hooks, package.parent):
                    folder.mkdir(parents=True, exist_ok=True)
                for file, text in ((hooks / ".gitignore", "*"), (hooks / "h", "run"), (package, "run"),
                                   (hooks / "husky.sh", ""), (hooks / "pre-commit", f"#!/usr/bin/env sh\n{shim}")):
                    file.write_text(text)
                for name, text in (("pre-commit", "curl example.org"), ("h", "changed"), ("extra", "")):
                    before = (hooks / name).read_text() if (hooks / name).exists() else None
                    (hooks / name).write_text(text)
                    self.cli("release", task["lease"], error=f".husky/_/{name}")
                    (hooks / name).unlink() if before is None else (hooks / name).write_text(before)
                self.cli("release", task["lease"])
                self.assertTrue((hooks / "pre-commit").exists())

    def test_files_git_reports_as_changed_from_the_start_cost_no_workspace(self):
        (self.repo / "w.txt").write_bytes(b"one\r\ntwo\r\n")
        self.commit("crlf")
        (self.repo / ".gitattributes").write_text("*.txt text\n")
        self.git("add", ".gitattributes")
        self.git("commit", "-qm", "normalize later")
        for name in ("one", "two"):
            self.acquire(name, error="changes in 'w.txt'")
            self.assertEqual(self.slots(), {})
            self.assertEqual(self.git("branch", "--list", name), "")
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)

    def test_a_refusal_says_how_to_get_the_workspace_back(self):
        for name in ("docs", "src"):
            (self.repo / name).mkdir()
            (self.repo / name / "file").touch()
        self.commit("folders")
        self.git("sparse-checkout", "set", "docs")
        task = self.acquire("sparse")
        self.cli("release", task["lease"], error="git sparse-checkout disable")
        self.git("sparse-checkout", "disable", cwd=task["path"])
        (Path(task["path"]) / "work").write_text("saved")
        self.commit("work", cwd=task["path"])
        saved = self.cli("release", task["lease"])["commit"]
        self.git("branch", "-D", "sparse")
        self.git("update-ref", "-d", f"refs/twiggle/kept/{saved}")  # Older versions didn't keep one.
        self.cli("gc", "--remove", task["id"], error=f"git branch NAME {saved[:12]}")
        self.git("branch", "kept", saved[:12])
        self.assertEqual(self.acquire("next")["id"], task["id"])

    def test_a_squash_merge_and_deleted_branch_cost_neither_the_workspace_nor_the_commit(self):
        ids, commits = set(), []
        for name in ("one", "two"):
            task = self.acquire(name)
            (Path(task["path"]) / name).write_text("work")
            commits.append(self.commit(name, cwd=task["path"]))
            self.cli("release", task["lease"])
            self.git("merge", "-q", "--squash", name)
            self.commit(f"{name} squashed")
            self.git("branch", "-D", name)
            ids.add(task["id"])
        self.assertEqual(len(ids), 1)
        self.cli("gc", "--remove", ids.pop())
        # Nothing but Twiggle's refs holds the commits now, and they are easy to get back.
        self.git("reflog", "expire", "--expire=now", "--all")
        self.git("gc", "-q", "--prune=now")
        self.git("branch", "back", commits[0])
        self.assertEqual(self.git("show", "back:one"), "work")
        self.assertEqual(self.git("for-each-ref", "--format=%(refname)", "refs/twiggle").splitlines(),
                         sorted(f"refs/twiggle/kept/{commit}" for commit in commits))

    def test_a_release_that_cannot_keep_its_commit_is_undone(self):
        task = self.acquire("task")
        blocker = self.repo / ".git/refs/twiggle"
        blocker.write_text("")
        self.cli("release", task["lease"], error="refs/twiggle")
        self.assertEqual(self.git("branch", "--show-current", cwd=task["path"]), "task")
        blocker.unlink()
        self.cli("release", task["lease"])

    def test_a_handoff_keeps_its_commit_too(self):
        task = self.acquire("loan", "--handoff")
        (self.repo / "work").write_text("work")
        saved = self.commit("work")
        self.cli("release", task["lease"])
        self.git("branch", "-D", "loan")
        self.assertEqual(self.git("rev-parse", f"refs/twiggle/kept/{saved}"), saved)

    def test_six_releases_of_one_commit_all_succeed(self):
        tasks = [self.acquire(f"task/{number}") for number in range(6)]
        with ThreadPoolExecutor(max_workers=6) as workers:
            list(workers.map(lambda task: self.cli("release", task["lease"]), tasks))
        self.assertEqual(self.git("for-each-ref", "--format=%(objectname)", "refs/twiggle"), tasks[0]["base"])

    def test_a_full_pool_names_workspaces_set_up_from_an_earlier_lockfile(self):
        self.git("config", "twiggle.poolLimit", "1")
        task = self.acquire("one")
        self.cli("release", task["lease"])
        data = json.loads(self.registry.read_text())
        data["slots"][task["id"]].update(npm_key="old", npm_fingerprint="old")
        self.registry.write_text(json.dumps(data))
        self.acquire("two", error=f"twiggle gc --remove {task['id']}")
        self.assertEqual(self.acquire("two", "--cold")["id"], task["id"])

    def test_a_handoff_cut_short_can_be_recovered_while_the_checkout_is_in_use(self):
        self.hook(FAIL)
        self.cli("acquire", "loan", "--owner", "me", "--handoff", error="twiggle recover loan")
        self.hook(None)
        with subprocess.Popen(["sleep", "60"], cwd=self.repo) as shell:
            try:
                self.assertEqual(self.recover("loan")["workspace"], "kept")
            finally:
                shell.kill()
        self.assertEqual(self.slots(), {})
        self.git("switch", "-q", "main")
        self.acquire("again", "--handoff")

    def test_a_missing_pool_folder_is_named_with_the_way_back(self):
        self.cli("enable")
        task = self.cli("work", "claude", "task", "--cold")
        pool = Path(task["path"]).parent
        shutil.rmtree(pool)
        self.cli("release", task["lease"], error=f"mkdir -m 700 {pool}")
        pool.mkdir(mode=0o700)
        self.assertEqual(self.recover("task")["workspace"], "removed")

    def test_layouts_without_a_primary_checkout_are_refused_before_anything_changes(self):
        self.submodule()
        apart, bare = self.repo.parent / "apart", self.repo.parent / "bare"
        self.git("clone", "-q", f"--separate-git-dir={self.repo.parent / 'apart.git'}", self.repo, apart)
        self.git("clone", "-q", "--bare", self.repo, bare)
        self.git("worktree", "add", "-q", self.repo.parent / "tree", "main", cwd=bare)
        for folder in (self.repo / "lib", apart, self.repo.parent / "tree"):
            with self.subTest(folder.name):
                self.cli("enable", cwd=folder, error="need an ordinary clone")
                self.git("config", "--local", "twiggle.enabled", "true", cwd=folder)
                self.cli("work", "claude", "task", cwd=folder, error="need an ordinary clone")
                self.cli("disable", cwd=folder)
        self.cli("enable")
        linked = self.acquire("linked")["path"]
        self.assertTrue(self.cli("enable", cwd=linked)["enabled"])

    def test_a_repository_without_commits_says_so(self):
        empty = self.repo.parent / "empty"
        self.git("init", "-q", empty)
        self.cli("enable", cwd=empty)
        self.cli("work", "claude", "task", cwd=empty, error="no commits yet")

    def test_a_stop_during_optional_cleanup_still_reports_the_release(self):
        old, task = self.acquire("old", "--cold"), self.acquire("task", "--cold")
        self.cli("release", old["lease"])
        self.age_slots(old["id"])
        shims, marker = self.repo.parent / "shims", self.repo.parent / "checking"
        shims.mkdir()
        (shims / "lsof").write_text(f"#!/bin/sh\ncase \"$*\" in *+D*) touch '{marker}'; exec sleep 30;; esac\nexit 1\n")
        (shims / "lsof").chmod(0o755)
        env = dict(self.env, PATH=f"{shims}{os.pathsep}{self.env['PATH']}", TWIGGLE_LISTENER_SCAN="lsof")
        process = subprocess.Popen([CLI, "-C", self.repo, "release", task["lease"]], env=env, text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        deadline = time.monotonic() + 20
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(marker.exists())
        os.killpg(process.pid, signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=20)
        self.assertEqual(process.returncode, 0, stderr)
        result = json.loads(stdout)
        self.assertEqual((result["action"], result["cleanup"]), ("released", {"skipped": "interrupted"}))
        self.assertFalse([slot for slot in self.slots().values() if slot.get("pending")])

    def test_a_leftover_writer_does_not_fail_a_finished_live_command(self):
        import runtime

        with patch.object(runtime.shutil, "rmtree", side_effect=OSError(39, "Directory not empty")), \
                runtime.launch_folder(self.repo.parent) as folder:
            Path(folder, "file").touch()
        self.assertTrue(Path(folder).is_dir())

    def test_a_command_killed_by_a_signal_exits_as_in_a_shell(self):
        task = self.acquire("task")
        done = subprocess.run([CLI, "-C", self.repo, "run", task["lease"], "--", "sh", "-c", "kill -9 $$"],
                              env=self.env, capture_output=True, check=False, timeout=30)
        self.assertEqual(done.returncode, 137)


class OtherDevice:
    """A folder entry on a disk that has been mounted again under another number."""

    def __init__(self, entry):
        self.entry = entry

    def __getattr__(self, name):
        return getattr(self.entry, name)

    def stat(self, **options):
        info = self.entry.stat(**options)
        return SimpleNamespace(**{name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
                               | {"st_dev": info.st_dev + 1})


class Remounted(RepoCase):
    """macOS, Btrfs, overlay and removable disks can get a new device number at
    every boot. Nothing about the files has changed."""

    @staticmethod
    def remounted():
        scandir = os.scandir

        class Listing:
            def __init__(self, folder):
                self.entries = scandir(folder)

            def __enter__(self):
                return map(OtherDevice, self.entries)

            def __exit__(self, *_):
                self.entries.close()

        return patch.object(os, "scandir", Listing)

    def test_content_stamps_ignore_the_device_number_but_not_a_replaced_file(self):
        root = self.repo.parent / "tree"
        (root / "pkg").mkdir(parents=True)
        (root / "pkg/index.js").write_text("one")
        for stamp in (python_env.tree_stamp, snapshots.contents_stamp):
            with self.subTest(stamp.__name__):
                saved, older = stamp(root), stamp(root, "0" * 64)
                self.assertTrue(saved.startswith("2:"))
                self.assertEqual(stamp(root, older), older)
                with self.remounted():
                    self.assertEqual(stamp(root, saved), saved)
                    self.assertNotEqual(stamp(root, older), older)
                (root / "pkg/new").write_text("two")
                os.replace(root / "pkg/new", root / "pkg/index.js")
                self.assertNotEqual(stamp(root, saved), saved)
                self.assertNotEqual(stamp(root, older), older)

    def older(self, key):
        """Rewrite a slot's records as a version up to 0.1.0b3 saved them."""
        file = self.repo / ".git/twiggle/registry.json"
        data = json.loads(file.read_text())
        slot = data["slots"][key]
        root = Path(slot["path"])
        for part, mark in slot["components"].items():
            folder = components.dependency_path(root, part)
            mark["directory"] = [folder.stat().st_dev, folder.stat().st_ino]
            if part == "python":
                packages = next(folder.glob("lib/python*/site-packages")).stat()
                mark["venv"].update({"interpreter": python_env.executable(folder / "bin/python", device=True),
                                     "site-packages": [packages.st_dev, packages.st_ino]})
                mark["python_context"].update(python_env.tools(self.env, device=True))
                mark["tree"] = python_env.tree_stamp(folder, mark["tree"][2:])
            else:
                mark["tree"] = snapshots.contents_stamp(folder, mark["tree"][2:])
        file.write_text(json.dumps(data))

    def test_setups_recorded_by_an_older_version_still_count(self):
        self.env.pop("VIRTUAL_ENV", None)
        (self.repo / "pyproject.toml").write_text("[project]\nname='x'\nversion='1'\n")
        (self.repo / ".gitignore").write_text("node_modules/\n.venv/\n")
        self.git("add", ".")
        self.git("commit", "-qm", "python")
        task = self.acquire("one")
        self.cli("run", "--prepare", task["lease"], "--", "sh", "-c",
                 "python3 -m venv --without-pip .venv && mkdir -p node_modules/a && echo 1 > node_modules/a/index.js")
        self.older(task["id"])
        self.cli("release", task["lease"])
        again = self.acquire("two")
        self.assertEqual(again["id"], task["id"])
        self.assertTrue(again["preparation_matches"], again)
        self.assertEqual(again["matching_components"], ["node", "python"])
        # An edit is still noticed through the older record.
        self.older(task["id"])
        (Path(task["path"]) / "node_modules/a/index.js").write_text("2")
        self.cli("release", again["lease"])
        self.assertNotIn("node", self.acquire("three")["matching_components"])


    def test_the_demo_runs_whatever_python_settings_the_shell_has(self):
        self.env["PYTHONSAFEPATH"] = "1"  # Python 3.11+ then leaves the script's folder out of sys.path.
        done = subprocess.run([CLI, "demo"], env=self.env, capture_output=True, text=True, check=False, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)


class Inputs(unittest.TestCase):
    def test_files_that_decide_what_is_installed_are_recognized(self):
        for path, kind in {
            "requirements.txt": "python", "requirements-dev.txt": "python", "requirements_test.in": "python",
            "dev-requirements.txt": "python", "requirements/dev.txt": "python", "api/requirements/base.in": "python",
            "constraints.txt": "python", "requirements.lock": "python", "pdm.lock": "python", "pylock.toml": "python",
            "patches/left-pad+1.3.0.patch": "node", "web/patches/@scope__a@2.0.0.patch": "node",
            ".yarn/patches/typescript-npm-5.patch": "node", ".pnpmfile.cjs": "node",
            "docs/requirements.md": None, "requirements/README.md": None, "patches/0001-fix.patch": None,
            "notes.txt": None, "myrequirements.txt": None,
        }.items():
            with self.subTest(path):
                self.assertEqual(discovery.kind_of(path), kind)

    def test_such_a_file_belongs_to_the_project_above_its_folder(self):
        inputs = {"api/uv.lock": "100644 blob 1", "api/pyproject.toml": "100644 blob 2",
                  "api/requirements/dev.txt": "100644 blob 3", "web/pyproject.toml": "100644 blob 4"}
        before = discovery.fingerprints(inputs)
        after = discovery.fingerprints({**inputs, "api/requirements/dev.txt": "100644 blob 9"})
        self.assertNotEqual(before["python:api"], after["python:api"])
        self.assertTrue(discovery.affects("python:api", "api/requirements/dev.txt"))
        self.assertFalse(discovery.affects("python:web", "api/requirements/dev.txt"))
        self.assertEqual(components.roots({"component_fingerprints": {"python": 1, "python:api": 2},
                                           "inputs": ["requirements/dev.txt"]}), {"python", "python:api"})


class SyncInputs(RepoCase):
    def python(self, extra):
        (self.repo / "pyproject.toml").write_text(f"[project]\nname='x'\nversion='1'\n{extra}")
        (self.repo / "uv.lock").write_text("version = 1\n")
        (self.repo / ".gitignore").write_text(".venv/\n")
        (self.repo / "requirements").mkdir(exist_ok=True)
        (self.repo / "requirements/dev.txt").write_text("pytest\n")
        self.git("add", ".")
        self.git("commit", "-qm", "python")
        with patch.dict(os.environ, self.env):
            return sync_managers.inputs(self.repo, "python")

    def test_other_tools_may_name_files_in_pyproject(self):
        name, _ = self.python('[tool.hatch.version]\npath = "src/x/__init__.py"\n')
        self.assertEqual(name, "uv")
        for spec in ('[tool.uv.sources]\ny = { path = "../y" }\n', '[tool.uv.sources.y]\npath = "../y"\n',
                     '[tool.poetry.dependencies]\ny = { path = "../y" }\n', '["tool".uv.sources]\ny = {path = "../y"}\n',
                     '[tool.hatch.version]\npath = "a.py"\n[tool.uv.sources]\ny = { path = "../y" }\n'):
            with self.subTest(spec), self.assertRaisesRegex(discovery.Refused, "project-local wheel"):
                self.python(spec)


if __name__ == "__main__":
    unittest.main()
