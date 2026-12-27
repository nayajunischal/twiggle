"""Exercise the CLI in real disposable worktrees, with no registry downloads."""

import json
import os
import select
import shutil
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import sync_fixture as fixture
from test_twiggle import RepoCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/twiggle/scripts"))
import dependency_sync
import sync_managers
import sync_verify
import test_twiggle
from discovery import Refused
from registry import Registry, reserve


def resources(**overrides):
    return {"pressure": {"cpu": False, "memory": False, "disk": False, **overrides}}


def sync_cli(**pressure):
    return [sys.executable, "-EBS", Path(__file__).resolve().with_name("sync_cli.py"),
            json.dumps(resources(**pressure))]


class DependencySync(RepoCase):
    def setUp(self):
        super().setUp()
        self.env = fixture.offline(self.env)
        self.env.pop("VIRTUAL_ENV", None)
        self.env["POETRY_KEYRING_ENABLED"] = "false"
        self.env["NODE_COMPILE_CACHE"] = str(self.seed.parent / "node-bytecode")

    def commit(self, message="test setup"):
        self.git("add", ".")
        self.git("commit", "-qm", message)

    def prepare(self, name):
        self.part = "node" if name in fixture.NODE else "python"
        self.git("rm", "-q", "package-lock.json", "package.json")
        version = sync_managers.VERSIONS
        if not shutil.which(name):
            self.skipTest(f"{name} not installed")
        if name in version:
            result = subprocess.run([name, "--version"], cwd=self.repo, env=self.env,
                                    capture_output=True, text=True, timeout=30, check=False)
            if version[name] not in result.stdout and not (name == "uv" and sync_managers.OFFLINE_UV in result.stdout):
                self.skipTest(f"{name} version unavailable offline")
        fixture.project(self.repo, name, fixture.INITIAL, self.env, version=version.get(name))
        self.commit()
        return self.acquire("initial", "--needs", self.part)

    def test_legacy_uv_requires_explicit_offline_mode(self):
        manager = sync_managers.Manager(self.repo, "uv", "python", {}, None)
        with patch.object(manager, "command", return_value="uv 0.12.15"), \
                patch.object(sync_managers, "tool_evidence", return_value={}):
            with self.assertRaisesRegex(Refused, "UV_OFFLINE=1"):
                manager.context()
            manager.env["UV_OFFLINE"] = "1"
            self.assertTrue(manager.context())

    def sync(self, task, *opts, failure=False, **pressure):
        proc = subprocess.run([*sync_cli(**pressure), "-C", self.repo, "sync", "--needs", self.part, "--json",
                               *opts, task["lease"]], cwd=self.repo, env=self.env, text=True, capture_output=True,
                              check=False, timeout=60)
        self.assertEqual(proc.returncode, int(failure), proc.stdout + proc.stderr)
        self.assertNotIn(task["lease"], proc.stdout + proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["verified"], not failure and "--dry-run" not in opts)
        return result

    def execute(self, task, *, incremental=False):
        args = SimpleNamespace(lease=task["lease"], needs=self.part, dry_run=False, incremental=incremental)
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(dependency_sync, "budget", return_value=resources()):
            dependency_sync.execute(Registry(self.repo), args, {})

    def exercise(self, name, *, shared=False):
        """Install, reuse, refresh and compare with a clean install. Previews, refusals
        and later releases don't depend on the manager, so only one test needs them."""
        task = self.prepare(name)
        root = Path(task["path"])
        if shared:
            preview = self.sync(task, "--dry-run")
            self.assertEqual(preview["predicted_action"], "clean")
            self.assertTrue(preview["deferred_checks"])
            self.assertFalse((root / ".venv").exists())
        self.assertEqual(self.sync(task)["action"], "installed")
        stable = (root / "node_modules/twstable/package.json" if self.part == "node" else
                  next(root.glob(".venv/lib/python*/site-packages/twstable/__init__.py")))
        repeat = task
        if shared:
            self.cli("release", task["lease"])
            (self.repo / "README").write_text("source change")
            self.commit()
            repeat = self.acquire("repeat", "--needs", self.part)
        self.assertEqual(self.sync(repeat)["action"], "reused")
        self.cli("release", repeat["lease"])
        fixture.project(self.repo, name, fixture.UPDATED, self.env, version=sync_managers.VERSIONS.get(name))
        self.commit()
        update = self.acquire("updated", "--needs", self.part)
        self.assertEqual(task["id"], update["id"])
        self.assertEqual(update["components"][self.part], "stale")
        if shared:
            self.assertEqual(self.sync(update, "--dry-run")["predicted_action"], "clean")
            self.assertEqual(self.sync(update, "--dry-run", "--incremental")["predicted_action"], "refresh")
            self.cli("run", "--level", "test", "--needs", self.part, update["lease"], "--", "true",
                     error="verify required components")
        # Exercise an actual rollback copy with each manager's layout, before
        # measuring the identity of an unchanged file across a successful retry.
        saved = stable.read_bytes()

        def fail_install(manager):
            stable.write_bytes(b"partially overwritten")
            raise sync_managers.Failed("simulated cache miss")

        with patch.object(dependency_sync.Manager, "install", fail_install):
            with self.assertRaisesRegex(sync_managers.Failed, "cache miss"):
                self.execute(update, incremental=True)
        self.assertEqual(stable.read_bytes(), saved)
        if shared:
            self.assertNotIn(self.part, self.cli("check", update["lease"])["matching_components"])
        with stable.open("rb") as stream:
            result = self.sync(update, "--incremental")
            self.assertEqual(result["action"], "refreshed")
            self.assertTrue(os.path.samestat(os.fstat(stream.fileno()), stable.stat()))
        if self.part == "node":
            installed = {p.parent.name: json.loads(p.read_text())["version"]
                         for p in root.glob("node_modules/tw*/package.json")}
        else:
            installed = sync_verify.python_packages(root)
            installed.pop("pip", None)
        self.assertEqual(installed, fixture.UPDATED)
        if name == "poetry":  # The versions above are all there is to compare; another install takes 3 seconds.
            return
        reference = self.acquire("clean", "--needs", self.part)
        self.assertEqual(self.sync(reference)["action"], "installed")
        clean = Path(reference["path"])
        if self.part == "node":
            for name in installed:
                path = Path("node_modules") / name / "package.json"
                self.assertEqual((root / path).read_bytes(), (clean / path).read_bytes())
        else:
            self.assertEqual(sync_verify.python_packages(root), sync_verify.python_packages(clean))
        self.assertEqual(self.git("status", "--porcelain", cwd=root), "")
        self.cli("run", "--level", "test", "--needs", self.part, update["lease"], "--", "true")
        if shared:
            self.cli("release", reference["lease"])
            self.cli("release", update["lease"])

    def test_pnpm(self):
        self.exercise("pnpm")

    def test_yarn(self):
        self.exercise("yarn")

    def test_poetry(self):
        self.exercise("poetry")

    def test_uv(self):
        self.exercise("uv", shared=True)

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"), "requires npm")
    def test_npm_snapshot_and_reuse(self):
        self.part = "node"
        self.env.pop("npm_config_offline")
        test_twiggle.Workspaces.npm_fixture(self)
        task = self.acquire("first")
        self.cli("deps", task["lease"], "--strategy", "snapshot")
        self.assertEqual(self.sync(task)["action"], "reused")
        peer = self.acquire("second")
        self.assertEqual(self.sync(peer, "--dry-run")["predicted_action"], "restore")
        self.assertEqual(self.sync(peer)["action"], "restored")
        self.cli("release", peer["lease"])
        self.cli("release", task["lease"])
        lock = self.repo / "package-lock.json"
        lock.write_text(lock.read_text() + "\n")
        self.commit()
        # A capacity limit must never authorize overwriting either older tree.
        copies = [Path(t["path"]) / "node_modules/tiny-test/index.js" for t in (task, peer)]
        before = [path.stat() for path in copies]
        self.git("config", "twiggle.poolLimit", "2")
        self.acquire("blocked", "--needs", "node", error="pool full")
        for path, info in zip(copies, before):
            self.assertTrue(os.path.samestat(info, path.stat()))
        self.git("config", "--unset", "twiggle.poolLimit")
        fresh = self.acquire("newlock")
        self.assertNotIn(fresh["id"], (peer["id"], task["id"]))
        self.assertEqual(self.sync(fresh)["action"], "installed")

    def test_tampering_blocks_guarded_tests(self):
        task = self.prepare("pnpm")
        self.sync(task)
        (Path(task["path"]) / "node_modules/twstable/package.json").write_text("{}")
        args = ("run", "--level", "test", "--needs", "node", task["lease"], "--", "true")
        self.cli(*args, error="changed after sync")
        self.assertEqual(self.sync(task, failure=True)["action"], "review")
        self.cli(*args, error="verify required components")

    def test_unknown_or_linked_installation_and_dirty_inputs(self):
        task = self.prepare("uv")
        root = Path(task["path"])
        path = root / ".venv"
        path.symlink_to(self.repo)
        self.sync(task, failure=True)
        self.assertTrue(path.is_symlink())
        path.unlink()
        path.mkdir()
        (path / "keep").write_text("mine")
        self.sync(task, failure=True)
        self.assertEqual((path / "keep").read_text(), "mine")
        (root / "uv.lock").write_text("dirty")
        self.assertIn("commit setup", self.sync(task, failure=True)["reason"])

    def test_relative_path_cannot_select_a_different_manager_in_the_lease(self):
        task = self.prepare("uv")
        root = Path(task["path"])
        # The CLI is launched from the primary checkout. A relative PATH
        # entry would resolve differently in a package manager subprocess.
        local = root / "tools/uv"
        local.parent.mkdir()
        local.write_text("#!/bin/sh\ntouch manager-started\nexit 1\n")
        local.chmod(0o755)
        self.env["PATH"] = "tools" + os.pathsep + self.env["PATH"]
        self.assertEqual(self.sync(task, "--dry-run")["predicted_action"], "clean")
        result = self.sync(task, failure=True)
        self.assertFalse((root / "manager-started").exists())
        self.assertEqual(result["action"], "review")
        self.assertIn("PATH", result["reason"])

    def test_conflicting_locks_and_command_lock(self):
        task = self.prepare("pnpm")
        with reserve(Registry(self.repo).command_lock(task["id"])):
            self.assertIn("another command", self.sync(task, failure=True)["reason"])
        root = Path(task["path"])
        (root / "yarn.lock").touch()
        self.assertIn("one supported", self.sync(task, "--dry-run", failure=True)["reason"])

    def test_failed_refresh_restores_previous_environment_and_can_retry(self):
        task = self.prepare("uv")
        self.sync(task)
        self.cli("release", task["lease"])
        fixture.project(self.repo, "uv", fixture.UPDATED, self.env)
        self.commit()
        task = self.acquire("new")
        root = Path(task["path"])
        wheel = root / "vendor/twnew-1.0.0-py3-none-any.whl"
        wheel.rename(root / "withheld")
        self.sync(task, "--incremental", failure=True)
        self.assertEqual(sync_verify.python_packages(root), fixture.INITIAL)
        self.assertNotIn("python", self.cli("check", task["lease"])["matching_components"])
        (root / "withheld").rename(wheel)
        self.assertEqual(self.sync(task, "--incremental")["action"], "refreshed")

    def test_recover_after_interrupted_first_install(self):
        task = self.prepare("uv")
        root = Path(task["path"])

        def interrupted(manager):
            (root / ".venv").mkdir()
            (root / ".venv/partial").touch()
            raise SystemExit(99)

        with patch.object(dependency_sync.Manager, "install", interrupted):
            with self.assertRaises(SystemExit):
                self.execute(task)
        self.cli("release", task["lease"], error="interrupted transition")
        self.assertIn("recovered", self.sync(task, failure=True)["reason"])
        self.assertFalse((root / ".venv").exists())
        self.assertEqual(self.sync(task)["action"], "installed")

    def test_killed_uv_refresh_excludes_other_writers_and_recovers(self):
        """Stop a real sync after uv changed the packages, before verification."""
        task = self.prepare("uv")
        self.sync(task)
        self.cli("release", task["lease"])
        fixture.project(self.repo, "uv", fixture.UPDATED, self.env)
        self.commit()
        task = self.acquire("interrupted", "--needs", "python")
        root = Path(task["path"])
        token = task["lease"]
        # A pipe barrier makes the crash deterministic, without timing sleeps
        # or a special crash option in the shipped CLI.
        args = [*sync_cli(), "--pause-before-verify", "-C", self.repo, "sync", "--needs", "python",
                "--incremental", token]
        with subprocess.Popen(args, cwd=self.repo, env=self.env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                self.assertTrue(select.select([child.stdout], [], [], 30)[0], "sync never reached verification")
                self.assertEqual(child.stdout.readline(), b"verifying\n")
                self.assertEqual(sync_verify.python_packages(root), fixture.UPDATED)
                self.assertIn("another command", self.sync(task, failure=True)["reason"])
                self.cli("release", token, error="still changing this workspace")
                self.cli("run", "--level", "test", "--needs", "python", token, "--", "true",
                         error="still changing this workspace")
            finally:
                child.kill()
                child.wait(timeout=30)
        self.assertEqual(child.returncode, -signal.SIGKILL)
        self.cli("release", token, error="interrupted transition")
        self.assertIn("interrupted", self.sync(task, "--dry-run", failure=True)["reason"])
        result = self.sync(task, failure=True)
        self.assertIn("recovered", result["reason"])
        self.assertIn("incomplete installation", result["warning"])
        self.assertEqual(sync_verify.python_packages(root), fixture.INITIAL)
        self.cli("run", "--level", "test", "--needs", "python", token, "--", "true",
                 error="verify required components")
        self.assertEqual(self.sync(task, "--incremental")["action"], "refreshed")
        self.assertEqual(sync_verify.python_packages(root), fixture.UPDATED)
        self.cli("release", token)

    def test_invalid_wheel_causes_real_manager_failure_and_rollback(self):
        task = self.prepare("uv")
        self.sync(task)
        self.cli("release", task["lease"])
        fixture.project(self.repo, "uv", fixture.UPDATED, self.env)
        # The committed file exists and passes checkout validation. Only uv
        # can tell that these bytes cannot satisfy the locked package.
        wheel = Path("vendor/twnew-1.0.0-py3-none-any.whl")
        (self.repo / wheel).write_bytes(b"invalid wheel")
        self.commit()
        task = self.acquire("broken", "--needs", "python")
        root = Path(task["path"])
        result = self.sync(task, "--incremental", failure=True)
        self.assertEqual(result["action"], "failed")
        self.assertIn("uv sync exited", result["reason"])
        self.assertEqual(sync_verify.python_packages(root), fixture.INITIAL)
        self.assertEqual((root / wheel).read_bytes(), b"invalid wheel")
        self.assertEqual(self.git("status", "--porcelain", cwd=root), "")
        self.cli("run", "--level", "test", "--needs", "python", task["lease"], "--", "true",
                 error="verify required components")

    def test_read_only_preview_without_tools(self):
        self.part = "node"
        (self.repo / "package-lock.json").unlink()
        (self.repo / "package.json").write_text('{"name":"test","packageManager":"pnpm@10.27.0"}')
        (self.repo / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n")
        self.commit()
        task = self.acquire("preview")
        registry = Registry(self.repo)
        before = registry.file.read_bytes()
        with patch.object(dependency_sync.Manager, "command", side_effect=AssertionError("tool called")):
            report = {}
            args = SimpleNamespace(lease=task["lease"], needs=self.part, dry_run=True, incremental=False)
            dependency_sync.execute(registry, args, report)
        self.assertEqual(report["predicted_action"], "clean")
        self.assertEqual(registry.file.read_bytes(), before)
        self.assertFalse((Path(self.env["XDG_STATE_HOME"]) / "twiggle/sync").exists())
        self.cli("run", "--level", "test", "--needs", "node", task["lease"], "--", "true",
                 error="verify required components")

    def test_clean_fallback_and_preservation_on_verification_failure(self):
        task = self.prepare("uv")
        self.sync(task)
        root = Path(task["path"])
        old = (root / ".venv").stat()
        (root / "node_modules").mkdir()
        keep = root / "node_modules/keep"
        keep.write_text("unrelated")
        self.env["UV_CONCURRENT_DOWNLOADS"] = "2"
        with patch.object(dependency_sync.Manager, "verify", side_effect=Refused("wrong graph")):
            with self.assertRaisesRegex(Refused, "wrong graph"):
                self.execute(task, incremental=True)
        self.assertTrue(os.path.samestat(old, (root / ".venv").stat()))
        self.assertEqual(sync_verify.python_packages(root), fixture.INITIAL)
        self.assertEqual(self.sync(task, "--incremental")["action"], "installed")
        self.assertEqual(keep.read_text(), "unrelated")

    def test_pressure_defers_without_replacing_the_environment(self):
        task = self.prepare("uv")
        self.sync(task)
        root = Path(task["path"])
        before = (root / ".venv").stat()
        self.env["UV_CONCURRENT_DOWNLOADS"] = "2"
        for name in ("cpu", "memory", "disk"):
            for flag in (True, None):
                with self.subTest(resource=name, pressure=flag):
                    result = self.sync(task, failure=True, **{name: flag})
                    self.assertEqual(result["action"], "deferred")
                    self.assertEqual(result["reason"], f"{name} pressure" + ("" if flag else " unknown"))
                    self.assertTrue(os.path.samestat(before, (root / ".venv").stat()))
                    self.assertFalse(self.cli("check", task["lease"])["matching_components"])
        self.assertEqual(self.sync(task)["action"], "installed")

    def test_replaced_output_leaves_recovery_pending(self):
        task = self.prepare("uv")
        root = Path(task["path"])
        target = root / ".venv"

        def replace(manager):
            target.rename(root / "saved")
            target.mkdir()
            (target / "keep").touch()
            raise Refused("changed")

        with patch.object(dependency_sync.Manager, "verify", replace):
            with self.assertRaisesRegex(sync_managers.Failed, "recovery incomplete"):
                self.execute(task)
        self.assertTrue((target / "keep").exists())
        self.cli("release", task["lease"], error="interrupted transition")
        self.assertIn("recovery incomplete", self.sync(task, failure=True)["reason"])
        target.rename(root / "unrelated")
        (root / "saved").rename(target)
        self.assertIn("recovered", self.sync(task, failure=True)["reason"])
        self.assertTrue((root / "unrelated/keep").exists())

    def test_pnpm_real_links_and_manifest_validation(self):
        task = self.prepare("pnpm")
        root = Path(task["path"])
        self.sync(task)
        modules = root / "node_modules"

        def verify():
            sync_verify.pnpm(root, lambda *args: subprocess.check_output(
                ["pnpm", *args], cwd=root, env=self.env, text=True))

        target = modules / "twold"
        (modules / "unexpected").mkdir()
        with self.assertRaises(Refused):
            verify()
        (modules / "unexpected").rmdir()
        manifest = target / "package.json"
        manifest.write_text('{"name":"twold","version":"9.9.9"}')
        with self.assertRaises(Refused):
            verify()
        target.unlink()
        with self.assertRaises(Refused):
            verify()
        target.symlink_to("twchange")
        with self.assertRaises(Refused):
            verify()

    def test_pnpm_transitive_link_must_resolve_to_the_locked_copy(self):
        modules = self.repo / "node_modules"
        store = modules / ".pnpm"
        parent = store / "parent@1/node_modules/parent"
        child = store / "child@2/node_modules/child"
        for path in [parent, child]:
            path.mkdir(parents=True)
        (parent / "package.json").write_text('{"name":"parent","version":"1","dependencies":{"child":"2"}}')
        (child / "package.json").write_text('{"name":"child","version":"2"}')
        (modules / "parent").symlink_to(parent.relative_to(modules))
        edge = parent.parent / "child"
        edge.symlink_to(os.path.relpath(child, edge.parent))
        record = {"path": str(parent), "version": "1", "dependencies": {"child": {"path": str(child), "version": "2"}}}
        locked = json.dumps([{"path": str(self.repo), "dependencies": {"parent": record}}])
        self.assertEqual(sync_verify.pnpm(self.repo, lambda *args: locked), 2)
        edge.unlink()
        edge.symlink_to("parent")
        with self.assertRaises(Refused):
            sync_verify.pnpm(self.repo, lambda *args: locked)

    def test_pnpm_follows_an_alias_to_the_real_package(self):
        modules = self.repo / "node_modules"
        real = modules / ".pnpm/real@1/node_modules/real"
        real.mkdir(parents=True)
        (real / "package.json").write_text('{"name":"real","version":"1"}')
        (modules / "nick").symlink_to(real.relative_to(modules))
        record = {"from": "real", "path": str(real), "version": "1"}
        locked = json.dumps([{"path": str(self.repo), "dependencies": {"nick": record}}])
        self.assertEqual(sync_verify.pnpm(self.repo, lambda *args: locked), 1)
        (real / "package.json").write_text('{"name":"nick","version":"1"}')
        with self.assertRaises(Refused):
            sync_verify.pnpm(self.repo, lambda *args: locked)

    def test_yarn_follows_an_alias_to_the_real_package(self):
        folder = self.repo / "node_modules/nick"
        folder.mkdir(parents=True)
        (folder / "package.json").write_text('{"name":"real","version":"1.0.0"}')
        rows = [{"value": "x@workspace:.", "children": {"Dependencies": [
                    {"descriptor": "nick@npm:real@1.0.0", "locator": "real@npm:1.0.0"}]}},
                {"value": "real@npm:1.0.0", "children": {"Version": "1.0.0"}}]
        info = "\n".join(map(json.dumps, rows))
        self.assertEqual(sync_verify.yarn(self.repo, lambda *args: info), 1)
        folder.rename(folder.with_name("real"))
        with self.assertRaises(Refused):
            sync_verify.yarn(self.repo, lambda *args: info)

    def test_uv_excludes_unused_project_extra_but_requires_default_group(self):
        task = self.prepare("uv")
        root = Path(task["path"])
        spec = root / "pyproject.toml"
        for name in ("optional", "required"):
            path = fixture.archive(root, name, "1.0.0", False)
            with spec.open("a") as stream:
                stream.write(f'{name}={{path="{path}"}}\n')
        with spec.open("a") as stream:
            stream.write('[project.optional-dependencies]\ni18n=["optional"]\n'
                         '[dependency-groups]\ndev=["required"]\n')
        subprocess.run(["uv", "lock"], cwd=root, env=self.env, check=True, capture_output=True)
        self.git("add", ".", cwd=root)
        self.git("commit", "-qm", "optional translation and required development tools", cwd=root)
        self.assertEqual(self.sync(task)["packages"], 4)
        expected = {**fixture.INITIAL, "required": "1.0.0"}
        self.assertEqual(sync_verify.python_packages(root), expected)
        graph = subprocess.check_output(["uv", "tree", "--locked", "--format", "json"], cwd=root,
                                        env=self.env, stderr=subprocess.DEVNULL)
        for invalid in (fixture.INITIAL, {**expected, "optional": "1.0.0"}):
            with patch.object(sync_verify, "python_packages", return_value=invalid), self.assertRaises(Refused):
                sync_verify.uv(root, lambda *args: graph)

    def test_uv_checks_inventory_even_if_manager_reports_success(self):
        task = self.prepare("uv")
        root = Path(task["path"])
        self.sync(task)
        graph = subprocess.check_output(["uv", "tree", "--locked", "--format", "json"], cwd=root,
                                        env=self.env, stderr=subprocess.DEVNULL)
        dist = next(root.glob(".venv/lib/python*/site-packages/twold-*.dist-info"))
        extra = dist.with_name("extra-1.0.0.dist-info")
        extra.mkdir()
        (extra / "METADATA").write_text("Name: extra\nVersion: 1.0.0\n")
        with self.assertRaises(Refused):
            sync_verify.uv(root, lambda *args: graph)
        shutil.rmtree(extra)
        (dist / "METADATA").write_text("Name: twold\nVersion: 2.0.0\n")
        with self.assertRaises(Refused):
            sync_verify.uv(root, lambda *args: graph)
        shutil.rmtree(dist)
        with self.assertRaises(Refused):
            sync_verify.uv(root, lambda *args: graph)
