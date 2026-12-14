"""Exercise the public CLI against disposable local repos, including real process locks."""

import base64
import concurrent.futures
import hashlib
import io
import json
import os
import select
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "twiggle"


class Workspaces(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "test project"
        self.env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_TERMINAL_PROMPT="0", GIT_AUTHOR_EMAIL="test@example.org",
                        GIT_AUTHOR_NAME="Tester", GIT_COMMITTER_NAME="Tester",
                        GIT_COMMITTER_EMAIL="test@example.org")
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.repo / "README").write_text("base")
        (self.repo / ".gitignore").write_text("node_modules/\n.env\n")
        (self.repo / "package.json").write_text('{"scripts":{"test":"false"}}')
        (self.repo / "package-lock.json").write_text("{}")
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def git(self, *args, cwd=None):
        return subprocess.check_output(["git", *args], env=self.env, cwd=cwd or self.repo,
                                       text=True).strip()

    def cli(self, *args, cwd=None, error=None):
        result = subprocess.run([CLI, "-C", cwd or self.repo, *args], env=self.env,
                                capture_output=True, text=True, timeout=30, check=False)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        if result.stdout:
            return json.loads(result.stdout)

    def acquire(self, name, *args):
        return self.cli("acquire", name, "--owner", f"tool:{name}", *args)

    def test_inspect_allocates_nothing_and_external_worktrees_are_protected(self):
        other = self.repo.parent / "other tool"
        self.git("worktree", "add", "-q", "-b", "foreign", other)
        (self.repo / "README").write_text("local change")
        (self.repo / ".env").write_text("SECRET=value")
        info = self.cli("inspect", cwd=other)
        self.assertEqual([s["kind"] for s in info["worktrees"]], ["primary", "external"])
        self.assertEqual(info["profile"]["scripts"], {"package.json": ["test"]})
        self.assertFalse((self.repo / ".git/twiggle").exists())
        self.cli("acquire", "bad", "--owner", "test", "--handoff", error="changes")
        task = self.acquire("new")
        self.assertNotIn(Path(task["path"]), [self.repo, other])
        self.assertEqual((self.repo / "README").read_text(), "local change")
        self.assertEqual(self.git("branch", "--show-current", cwd=other), "foreign")
        self.assertNotIn("SECRET", json.dumps(task))

    def test_handoff_restores_branch_without_pooling_and_preserves_ignored_file(self):
        self.git("switch", "-qc", "my-work")
        (self.repo / ".env").write_text("private")
        task = self.acquire("borrow", "--handoff")
        self.assertEqual(Path(task["path"]), self.repo)
        self.assertEqual(self.git("branch", "--show-current"), "borrow")
        self.cli("acquire", "second", "--handoff", "--owner", "test", error="registered")
        self.cli("release", task["lease"])
        self.assertEqual(self.git("branch", "--show-current"), "my-work")
        self.assertEqual((self.repo / ".env").read_text(), "private")
        self.assertEqual(self.cli("inspect")["worktrees"][0]["state"], "protected")

    def test_refused_checkout_does_not_strand_the_slot(self):
        self.git("branch", "topic")
        first = self.acquire("first")
        self.cli("release", first["lease"])
        # This branch is a valid name, but conflicts with the existing topic ref.
        self.cli("acquire", "topic/fix", "--owner", "failed", error="topic")
        self.assertEqual(self.acquire("second")["id"], first["id"])

    def test_upgrade_keeps_existing_reservations_and_lock_domain(self):
        (self.repo / ".git/patch-env").mkdir()
        first = self.acquire("existing")
        self.assertTrue((self.repo / ".git/patch-env/registry.json").exists())
        self.assertNotEqual(self.acquire("parallel")["path"], first["path"])
        self.cli("release", first["lease"])
        self.assertEqual(self.acquire("next")["id"], first["id"])
        self.assertFalse((self.repo / ".git/twiggle").exists())

    def test_remote_default_without_pulling_local_branch(self):
        origin = self.repo.parent / "origin"
        self.git("clone", "-q", self.repo, origin)
        self.git("switch", "-qc", "trunk", cwd=origin)
        self.git("commit", "--allow-empty", "-qm", "new remote default", cwd=origin)
        self.git("remote", "add", "origin", origin)
        before = self.git("rev-parse", "HEAD")
        task = self.acquire("from-origin")
        self.assertEqual(task["base"], self.git("rev-parse", "HEAD", cwd=origin))
        self.assertNotEqual(before, task["base"])
        self.assertEqual(before, self.git("rev-parse", "HEAD"))

    def test_six_concurrent_writers_and_stale_token(self):
        first = self.acquire("first")
        self.cli("release", first["lease"])
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as workers:
            tasks = list(workers.map(self.acquire, [f"task/{i}" for i in range(6)]))
        self.assertEqual(len({t["path"] for t in tasks}), 6)
        self.assertEqual(sum(t["path"] == first["path"] for t in tasks), 1)
        self.cli("release", first["lease"], error="expired")
        self.cli("run", first["lease"], "--", "false", error="expired")
        for task in tasks:
            self.assertEqual(self.cli("check", task["lease"])["branch"], task["branch"])
        listing = self.cli("inspect", cwd=tasks[-1]["path"])
        self.assertEqual(sum(t["state"] == "reserved" for t in listing["worktrees"]), 6)
        self.assertNotIn(tasks[0]["lease"], json.dumps(listing))

    def test_dirty_and_hidden_files_prevent_release_or_reuse(self):
        task = self.acquire("change")
        path = Path(task["path"])
        note = path / "new file"
        note.write_text("mine")
        self.cli("release", task["lease"], error="changes")
        self.git("add", ".", cwd=path)
        self.cli("release", task["lease"], error="changes")
        self.git("commit", "-qm", "save", cwd=path)
        saved = self.git("rev-parse", "HEAD", cwd=path)
        self.cli("release", task["lease"])
        (path / ".env").write_text("secret")
        self.cli("gc", "--remove", task["id"], error="ignored files")
        other = self.acquire("unrelated")
        self.assertNotEqual(other["path"], task["path"])
        self.assertEqual(self.git("rev-parse", "change"), saved)
        self.assertEqual(note.read_text(), "mine")

    def test_successful_setup_is_reused_and_lockfile_invalidates_it(self):
        a = self.acquire("original")
        self.cli("run", "--prepare", a["lease"], "--", sys.executable, "-c",
                 "from pathlib import Path; Path('node_modules').mkdir(); "
                 "Path('node_modules/example').write_text('installed')")
        self.cli("release", a["lease"])
        self.cli("gc", "--remove", a["id"], error="ignored files")
        b = self.acquire("next")
        self.assertTrue(b["preparation_matches"])
        self.assertTrue((Path(b["path"]) / "node_modules/example").is_file())
        lockfile = Path(b["path"]) / "package-lock.json"
        lockfile.write_text('{"version":2}')
        self.assertFalse(self.cli("check", b["lease"])["preparation_matches"])
        self.git("commit", "-qam", "bump package", cwd=b["path"])
        self.cli("release", b["lease"])
        c = self.acquire("new-dep", "--base", "next")
        self.assertFalse(c["preparation_matches"])
        self.assertEqual(c["base"], self.git("rev-parse", "next"))

    def npm_fixture(self):
        """Serve one generated tarball over loopback, independent of any npm registry."""
        self.env = {key: value for key, value in self.env.items()
                    if not key.lower().startswith(("npm_", "node_"))}
        self.env.update(npm_config_userconfig=os.devnull, npm_config_cache=str(self.repo.parent / "cache"),
                        npm_config_update_notifier="false", NO_PROXY="127.0.0.1")
        package = {"name": "tiny-test", "version": "1.0.0", "bin": {"tiny": "index.js"}}
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as tar:
            for name, content in [("package.json", json.dumps(package).encode()),
                                  ("index.js", b"#!/usr/bin/env node\nconsole.log(42)\n")]:
                info = tarfile.TarInfo("package/" + name)
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content))
        data = archive.getvalue()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response_only(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        self.env["npm_config_registry"] = url
        manifest = {"name": "example", "version": "1.0.0", "dependencies": {"tiny-test": "1.0.0"}}
        package.update(resolved=url + "/tiny-test.tgz",
                       integrity="sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode())
        lock = {"lockfileVersion": 3, "packages": {"": manifest, "node_modules/tiny-test": package}}
        (self.repo / "package.json").write_text(json.dumps(manifest))
        (self.repo / "package-lock.json").write_text(json.dumps(lock))
        self.git("commit", "-qam", "portable npm app")

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"), "requires npm and Node")
    def test_concurrent_npm_snapshot_is_isolated_and_invalidated(self):
        self.npm_fixture()
        tasks = [self.acquire(name) for name in ("first", "second")]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda t: self.cli("deps", t["lease"]), tasks))
        self.assertCountEqual([r["action"] for r in results], ["installed", "restored"])
        for result in results:
            self.assertGreaterEqual(result["cloned"] + result["copied"], 2)
        a, b = [Path(t["path"]) / "node_modules/tiny-test/index.js" for t in tasks]
        self.assertFalse(a.samefile(b))
        a.write_text("changed in first")
        self.assertEqual(self.cli("run", tasks[1]["lease"], "--", "node_modules/.bin/tiny"), 42)
        self.assertEqual(self.cli("deps", tasks[1]["lease"])["action"], "reused")
        third = self.acquire("third")
        self.assertEqual(self.cli("deps", third["lease"])["action"], "restored")
        self.assertEqual((Path(third["path"]) / "node_modules/tiny-test/index.js").read_bytes(),
                         b.read_bytes())
        self.assertFalse((self.repo / "node_modules").exists())
        # A changed lockfile must miss even though the original leases are still live.
        lockfile = Path(third["path"]) / "package-lock.json"
        lockfile.write_text(lockfile.read_text() + "\n")
        self.cli("deps", third["lease"], error="commit setup inputs")
        self.git("commit", "-qam", "changed lock", cwd=third["path"])
        newer = self.acquire("fourth", "--base", "third")
        self.assertEqual(self.cli("deps", newer["lease"])["action"], "installed")
        self.assertEqual(a.read_text(), "changed in first")
        self.env["NODE_ENV"] = "production"
        self.cli("deps", newer["lease"], error="already exists")
        other = self.acquire("production", "--base", "third")
        self.assertEqual(self.cli("deps", other["lease"])["action"], "installed")

    def test_snapshot_refuses_borrowed_lease_and_install_hooks(self):
        borrowed = self.acquire("lent", "--handoff")
        self.cli("deps", borrowed["lease"], error="managed pool")
        self.cli("release", borrowed["lease"])
        self.cli("deps", borrowed["lease"], error="expired")
        (self.repo / "package.json").write_text('{"scripts":{"postinstall":"false"}}')
        (self.repo / "package-lock.json").write_text('{"lockfileVersion":3,"packages":{"":{}}}')
        self.git("commit", "-qam", "requires postinstall")
        task = self.acquire("task")
        self.cli("deps", task["lease"], error="install hooks")
        self.assertFalse((Path(task["path"]) / "node_modules").exists())
        self.assertFalse((self.repo / ".git/twiggle/npm-snapshot").exists())

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"), "requires npm and Node")
    def test_npm_snapshot_rejects_escaping_links_and_existing_files(self):
        self.npm_fixture()
        first = self.acquire("first")
        self.cli("deps", first["lease"])
        second = self.acquire("second")
        modules = Path(second["path"]) / "node_modules"
        modules.mkdir()
        (modules / "mine").write_text("existing")
        self.cli("deps", second["lease"], error="already exists")
        self.assertEqual((modules / "mine").read_text(), "existing")
        snapshot = self.repo / ".git/twiggle/npm-snapshot/node_modules"
        (snapshot / "escape").symlink_to(Path(first["path"]) / "README")
        third = self.acquire("third")
        self.cli("deps", third["lease"], error="link leaves")
        self.assertFalse((Path(third["path"]) / "node_modules").exists())
        self.assertFalse(self.cli("check", third["lease"])["preparation_matches"])

    def test_live_limit_and_cleanup_while_running(self):
        tasks = [self.acquire(f"job/{n}") for n in range(4)]
        processes = []
        try:
            for task in tasks[:3]:
                p = subprocess.Popen([CLI, "-C", self.repo, "run", "--live", task["lease"],
                                      "--", sys.executable, "-c",
                                      "import os; print(os.environ['TWIGGLE_SLOT'], flush=True); input()"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=self.env)
                processes.append(p)
                self.assertTrue(select.select([p.stdout], [], [], 10)[0])
                self.assertEqual(p.stdout.readline().strip(), str(len(processes)).encode())
            self.cli("release", tasks[0]["lease"], error="running")
            self.cli("run", "--live", tasks[-1]["lease"], "--", "true", error="busy")
            self.cli("run", tasks[-1]["lease"], "--", "true")
        finally:
            for p in processes:
                p.communicate(input=b"\n", timeout=10)
        self.cli("run", "--live", tasks[-1]["lease"], "--", "true")
        self.cli("release", tasks[0]["lease"])

    @unittest.skipUnless(shutil.which("lsof"), "safe removal needs lsof")
    def test_cleanup_requires_ownership_and_keeps_branch(self):
        a = self.acquire("saved")
        self.cli("gc", "--remove", a["id"], error="reserved")
        self.cli("release", a["lease"])
        self.assertTrue(self.cli("gc")["dry_run"])
        self.assertTrue(Path(a["path"]).exists())
        self.git("worktree", "lock", a["path"])
        self.cli("gc", "--remove", a["id"], error="locked")
        self.git("worktree", "unlock", a["path"])
        self.cli("gc", "--remove", a["id"])
        self.assertFalse(Path(a["path"]).exists())
        self.assertEqual(self.git("rev-parse", "saved"), a["base"])
