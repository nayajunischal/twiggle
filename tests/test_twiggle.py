"""Exercise the public CLI against disposable local repos, including real process locks."""

import atexit
import base64
import concurrent.futures
import functools
import hashlib
import io
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import TCPServer

CLI = Path(__file__).resolve().parents[1] / "twiggle"


def local_git_variables():
    """Variables that point Git at one repository. A hook in a linked worktree
    exports GIT_DIR: a fixture that inherited it would commit into the real
    repository instead of its own temporary one."""
    known = {"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_IMPLICIT_WORK_TREE"}
    try:
        listed = subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True,
                                env={k: v for k, v in os.environ.items() if k not in known},
                                cwd=tempfile.gettempdir(), check=True, timeout=30).stdout.split()
    except (OSError, subprocess.SubprocessError):
        listed = []
    return known | set(listed)


for _name in local_git_variables():
    os.environ.pop(_name, None)  # Before any test copies the environment.

# A shell starts background jobs with Ctrl-C ignored, and every command a test
# starts would inherit that: `./check &` would fail the tests that press it.
signal.signal(signal.SIGINT, signal.default_int_handler)


def git_env():
    return dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                GIT_TERMINAL_PROMPT="0", GIT_AUTHOR_EMAIL="test@example.org",
                GIT_AUTHOR_NAME="Tester", GIT_COMMITTER_NAME="Tester",
                GIT_COMMITTER_EMAIL="test@example.org")


@functools.cache
def seed_repository():
    """Build the common initial commit once per test process. Only use copies."""
    folder = tempfile.TemporaryDirectory()
    atexit.register(folder.cleanup)
    seed = Path(folder.name).resolve() / "seed"
    seed.mkdir()
    env = git_env()

    def git(*args):
        subprocess.run(["git", *args], env=env, cwd=seed, check=True)

    # Omit the sample hooks, but keep the directory for tests that install hooks.
    git("init", "-q", "-b", "main", "--template=")
    (seed / ".git/hooks").mkdir(exist_ok=True)
    (seed / "README").write_text("base")
    (seed / ".gitignore").write_text("node_modules/\n.env\n")
    (seed / "package.json").write_text('{"scripts":{"test":"false"}}')
    (seed / "package-lock.json").write_text("{}")
    git("add", ".")
    # A detached maintenance run can remove objects/maintenance.lock midway
    # through the first copy. Keep this one-commit seed idle from here on.
    git("-c", "maintenance.auto=false", "commit", "-qm", "base")
    return seed


class RepoCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "test project"
        self.seed = seed_repository()
        self.env = git_env()
        self.env["XDG_STATE_HOME"] = str(self.repo.parent / "state")
        # Keep bytecode warm even for tests with a disposable HOME.
        self.env["XDG_CACHE_HOME"] = str(self.seed.parent / "cache")
        # A local clone would add a remote and could hard-link objects.
        shutil.copytree(self.seed, self.repo)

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

    def acquire(self, name, *args, error=None):
        return self.cli("acquire", name, "--owner", f"tool:{name}", *args, error=error)

    def snapshot_folder(self):
        clone = hashlib.sha256(os.fsencode(os.path.realpath(self.repo / ".git"))).hexdigest()[:32]
        return Path(self.env["XDG_STATE_HOME"]) / "twiggle/npm-snapshots" / clone

    def age_slots(self, *keys):
        file = self.repo / ".git/twiggle/registry.json"
        data = json.loads(file.read_text())
        for key in keys:
            data["slots"][key]["updated"] = 1
        file.write_text(json.dumps(data))


class Workspaces(RepoCase):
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

    def test_changed_checkout_is_quarantined_instead_of_rolling_back_the_journal(self):
        hook = self.repo / ".git/hooks/post-checkout"
        hook.write_text("#!/bin/sh\necho keep > unexpected.txt\n")
        hook.chmod(0o755)
        self.cli("acquire", "interrupted", "--owner", "first", error="unexpected checkout")
        hook.unlink()
        blocked = next(row for row in self.cli("inspect")["worktrees"] if row["kind"] == "pool")
        self.assertEqual(blocked["state"], "review")
        self.assertNotEqual(self.acquire("next")["path"], blocked["path"])
        self.cli("gc", "--remove", blocked["id"], error="twiggle recover interrupted")
        self.assertEqual((Path(blocked["path"]) / "unexpected.txt").read_text(), "keep\n")

    def test_source_only_task_leaves_the_warm_slot_available(self):
        warm, cold = self.acquire("warm"), self.acquire("cold")
        self.cli("run", "--prepare", warm["lease"], "--", "true")
        self.cli("release", cold["lease"])
        self.cli("release", warm["lease"])
        self.assertEqual(self.acquire("docs", "--cold")["id"], cold["id"])
        self.assertEqual(self.acquire("code")["id"], warm["id"])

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
        self.git("commit", "--allow-empty", "-qm", "next remote default", cwd=origin)
        self.assertEqual(self.acquire("later")["base"], self.git("rev-parse", "HEAD", cwd=origin))
        self.git("remote", "set-url", "origin", self.repo.parent / "unavailable")
        self.cli("acquire", "offline", "--owner", "stale", error="unavailable")
        self.assertEqual(self.acquire("offline", "--base", "main")["base"], before)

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

    def test_inventory_retries_a_vanished_registration_lock_only(self):
        import sys
        from unittest.mock import patch

        sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
        self.addCleanup(sys.path.pop, 0)
        import discovery

        vanished = discovery.Refused("fatal: failed to read '.git/worktrees/peer/locked': No such file or directory")
        with patch.object(discovery, "git", side_effect=[vanished, "worktree /repo\0locked maintenance\0\0"]):
            self.assertEqual(discovery.worktrees(self.repo)["/repo"]["locked"], "maintenance")
        for error, attempts in ((vanished, 6), (discovery.Refused("permission denied"), 1)):
            with patch.object(discovery, "git", side_effect=error) as call, patch.object(discovery.time, "sleep"):
                with self.assertRaises(discovery.Refused):
                    discovery.worktrees(self.repo)
                self.assertEqual(sum("worktree" in entry.args for entry in call.call_args_list), attempts)

    def test_commands_wait_out_a_worktree_another_process_is_still_creating(self):
        import sys
        from unittest.mock import patch

        sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
        self.addCleanup(sys.path.pop, 0)
        import discovery

        self.git("worktree", "add", "-q", "--detach", self.repo.parent / "peer")
        self.git("worktree", "add", "-q", "--detach", self.repo.parent / "old")
        self.git("remote", "add", "origin", self.repo)
        commondir = self.repo / ".git/worktrees/peer/commondir"
        complete, attempts = commondir.read_text(), []
        real = discovery.git

        def run(*args):
            attempts.append(args)
            try:
                return real(*args)
            except discovery.Refused:
                commondir.write_text(complete)  # The peer finishes after our first failure.
                raise

        for command in (("worktree", "list", "--porcelain", "-z"), ("branch", "--list", "main"),
                        ("fetch", "origin", "+HEAD:refs/twiggle/base"),
                        ("worktree", "remove", str(self.repo.parent / "old"))):
            with self.subTest(command=command), patch.object(discovery, "git", run):
                commondir.write_text("")  # What Git leaves for a moment, and refuses to read.
                attempts.clear()
                discovery.git_retried(self.repo, *command)
                self.assertEqual(len(attempts), 2)
        commondir.write_text("")  # Never finished: say so instead of waiting for ever.
        self.cli("status", "--json", error="commondir")

    def test_empty_peer_commondir_retries_only_before_local_writes(self):
        shim = self.repo.parent / "git"
        attempts = self.repo.parent / "attempts"
        self.env.update(REAL_GIT=shutil.which("git"), ATTEMPTS=str(attempts),
                        PATH=str(shim.parent) + os.pathsep + self.env["PATH"])
        shim.write_text("""#!/bin/sh
case " $* " in
  *" worktree add "*)
    echo add >> "$ATTEMPTS"
    if [ "$(wc -l < "$ATTEMPTS")" -eq 1 ]; then
      case "$PARTIAL" in
        branch) "$REAL_GIT" -C "$7" branch preserved ;;  # After the fixed options and -C.
        path) for arg do prev=$last; last=$arg; done; mkdir "$prev" ;;
      esac
      echo "fatal: failed to read .git/worktrees/peer/commondir: Undefined error: 0" >&2
      exit 128
    fi ;;
esac
exec "$REAL_GIT" "$@"
""")
        shim.chmod(0o755)
        self.assertTrue(Path(self.acquire("retry")["path"]).is_dir())
        self.assertEqual(attempts.read_text().splitlines(), ["add", "add"])
        for partial in ("branch", "path"):
            attempts.unlink()
            self.env["PARTIAL"] = partial
            branch = "preserved" if partial == "branch" else "path-created"
            self.cli("acquire", branch, "--owner", "test", error="commondir")
            self.assertEqual(attempts.read_text().splitlines(), ["add"])
        # Not replayed, but undone: neither the branch nor the slot is lost.
        self.assertEqual(self.git("branch", "--list", "preserved", "path-created"), "")
        del self.env["PARTIAL"]
        self.acquire("preserved")
        self.assertEqual(self.cli("status", "--json")["pool"], 2)

    def checkout_gate(self):
        hook = self.repo / ".git/hooks/post-checkout"
        hook.write_text('#!/bin/sh\nif [ "$TWIGGLE_TEST_GATE" ]; then\n'
                        '  echo ready > "$TWIGGLE_TEST_GATE/ready"\n'
                        '  read answer < "$TWIGGLE_TEST_GATE/continue"\nfi\n')
        hook.chmod(0o755)
        for name in ("ready", "continue"):
            os.mkfifo(self.repo.parent / name)
        ready = os.open(self.repo.parent / "ready", os.O_RDWR)
        gate = os.open(self.repo.parent / "continue", os.O_RDWR)
        self.addCleanup(os.close, ready)
        self.addCleanup(os.close, gate)
        return ready, gate

    def test_blocked_git_hook_does_not_block_another_checkout_or_lose_its_update(self):
        # A real checkout hook holds the first transition open while another agent
        # acquires and releases a different slot. No wall-time speed threshold.
        ready, gate = self.checkout_gate()
        with subprocess.Popen([CLI, "-C", self.repo, "acquire", "held", "--owner", "first"],
                              env=dict(self.env, TWIGGLE_TEST_GATE=str(self.repo.parent)),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as held:
            try:
                self.assertTrue(select.select([ready], [], [], 10)[0])
                other = self.acquire("independent")
                self.cli("release", other["lease"])
                self.cli("acquire", "held", "--owner", "third", error="branch")
            finally:
                os.write(gate, b"go\n")
                output, error = held.communicate(timeout=30)
        self.assertEqual(held.returncode, 0, error)
        first = json.loads(output)
        self.assertNotEqual(first["path"], other["path"])
        self.assertEqual(self.acquire("after")["id"], other["id"])
        self.cli("release", first["lease"])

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

    def test_yarn_install_state_survives_release_and_reuse_in_a_nested_project(self):
        app = self.repo / "apps/web"
        app.mkdir(parents=True)
        (app / ".gitignore").write_text(".yarn/*\n")
        (app / "package.json").write_text('{"private":true}')
        (app / "yarn.lock").write_text("# locked\n")
        self.git("add", ".")
        self.git("commit", "-qm", "nested Yarn project")
        task = self.acquire("yarn-setup")
        self.cli("run", "--prepare", task["lease"], "--", sys.executable, "-c",
                 "from pathlib import Path; p = Path('apps/web'); (p / '.yarn').mkdir(); "
                 "(p / '.yarn/install-state.gz').write_bytes(b'state'); "
                 "(p / 'node_modules').mkdir(); (p / 'packages/widget/node_modules').mkdir(parents=True)")
        web = Path(task["path"]) / "apps/web"
        artifacts = [web / name for name in (".yarn/install-state.gz", "node_modules", "packages/widget/node_modules")]
        original = [p.stat().st_ino for p in artifacts]
        self.cli("release", task["lease"])
        self.assertEqual(self.cli("status", "--json")["available"], 1)
        other = self.acquire("yarn-test")
        self.assertEqual(other["id"], task["id"])
        self.assertTrue(other["preparation_matches"])
        self.assertEqual([p.stat().st_ino for p in artifacts], original)
        self.assertEqual(artifacts[0].read_bytes(), b"state")
        (web / "yarn.lock").write_text("# changed\n")
        self.assertFalse(self.cli("check", other["lease"])["preparation_matches"])

    def test_yarn_exception_is_one_regular_file_and_never_authorizes_removal(self):
        (self.repo / ".gitignore").write_text(".yarn/*\n")
        self.git("commit", "-qam", "ignore Yarn artifacts")
        task = self.acquire("yarn")
        folder = Path(task["path"]) / ".yarn"
        folder.mkdir()
        state = folder / "install-state.gz"
        external = self.repo.parent / "private"
        external.write_text("untouched")
        state.symlink_to(external)
        self.cli("release", task["lease"], error=".yarn/install-state.gz")
        state.unlink()
        os.link(external, state)
        self.cli("release", task["lease"], error=".yarn/install-state.gz")
        state.unlink()
        state.mkdir()
        (state / "other").touch()
        self.cli("release", task["lease"], error=".yarn/install-state.gz/")
        (state / "other").unlink()
        state.rmdir()
        state.write_bytes(b"kept")
        extra = folder / "private\nsettings"
        extra.touch()
        self.cli("release", task["lease"], error=r".yarn/private\nsettings")
        extra.unlink()
        self.cli("release", task["lease"])
        self.cli("gc", "--remove", task["id"], error="ignored files")
        self.assertEqual(state.read_bytes(), b"kept")
        self.assertEqual(external.read_text(), "untouched")
        extra.touch()
        report = self.cli("status", "--json")
        self.assertEqual(report["available"], 0)
        self.assertNotIn(".yarn/", json.dumps(report))

    def test_typescript_build_info_survives_reuse_but_never_authorizes_removal(self):
        app = self.repo / "packages/widget"
        app.mkdir(parents=True)
        (app / "tsconfig.json").write_text('{"compilerOptions":{"incremental":true}}')
        (self.repo / ".gitignore").write_text("*.tsbuildinfo\n")
        self.git("add", ".")
        self.git("commit", "-qm", "incremental TypeScript project")
        task = self.acquire("typecheck")
        state = Path(task["path"]) / "packages/widget/tsconfig.tsbuildinfo"
        state.symlink_to(self.repo / "README")
        self.cli("release", task["lease"], error="tsconfig.tsbuildinfo")
        state.unlink()
        os.link(self.repo / "README", state)
        self.cli("release", task["lease"], error="tsconfig.tsbuildinfo")
        state.unlink()
        state.write_bytes(b"incremental")
        original = state.stat().st_ino
        other = state.with_name("unknown.tsbuildinfo")
        other.touch()
        self.cli("release", task["lease"], error="unknown.tsbuildinfo")
        other.unlink()
        self.cli("release", task["lease"])
        self.cli("gc", "--remove", task["id"], error="ignored files")
        next_task = self.acquire("recheck")
        self.assertEqual(next_task["id"], task["id"])
        self.assertEqual(state.stat().st_ino, original)
        self.assertEqual(state.read_bytes(), b"incremental")
        self.cli("release", next_task["lease"])

    def npm_fixture(self):
        """Serve one generated tarball over loopback, independent of any npm registry."""
        self.env = {key: value for key, value in self.env.items()
                    if not key.lower().startswith(("npm_", "node_"))}
        self.env.update(npm_config_userconfig=os.devnull, npm_config_cache=str(self.repo.parent / "cache"),
                        NODE_COMPILE_CACHE=str(self.seed.parent / "node-bytecode"),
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

        # The tarball handler needs neither HTTPServer's reverse DNS lookup
        # nor a half-second wait for serve_forever to notice shutdown.
        server = TCPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}"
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
        # Different npm settings must miss too, and never replace an existing tree.
        self.env["NODE_ENV"] = "production"
        self.cli("deps", newer["lease"], error="already exists")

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
        self.assertFalse((self.snapshot_folder() / "npm-snapshot").exists())

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"), "requires npm and Node")
    def test_patch_verification_leaves_source_index_and_dependencies_untouched(self):
        self.npm_fixture()
        task = self.acquire("verify")
        path = Path(task["path"])
        self.cli("deps", task["lease"])
        patch = self.repo.parent / "change.diff"
        (self.repo / "README").write_text("candidate\n")
        patch.write_text(self.git("diff", "--", "README") + "\n")
        output = self.cli("run", "--patch", patch, task["lease"], "--", sys.executable, "-c",
                          "from pathlib import Path; import json; "
                          "Path('node_modules/tiny-test/index.js').write_text('private edit'); "
                          "print(json.dumps([str(Path.cwd()), Path('README').read_text()]))")
        self.assertEqual(output[1], "candidate\n")
        self.assertFalse(Path(output[0]).exists())
        self.assertEqual(self.git("status", "--porcelain", cwd=path), "")
        self.assertEqual((path / "README").read_text(), "base")
        self.assertEqual(self.cli("run", task["lease"], "--", "node_modules/.bin/tiny"), 42)
        (self.repo / "package.json").write_text("{}\n")
        patch.write_text(self.git("diff", "--", "package.json") + "\n")
        self.cli("run", "--patch", patch, task["lease"], "--", "true", error="dependency inputs")

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"), "requires npm and Node")
    def test_npm_snapshot_rejects_escaping_links_and_existing_files(self):
        self.npm_fixture()
        first = self.acquire("first")
        self.cli("deps", first["lease"], "--strategy", "snapshot")
        second = self.acquire("second")
        modules = Path(second["path"]) / "node_modules"
        modules.mkdir()
        (modules / "mine").write_text("existing")
        self.cli("deps", second["lease"], error="already exists")
        self.assertEqual((modules / "mine").read_text(), "existing")
        snapshot = self.snapshot_folder() / "npm-snapshot/node_modules"
        (snapshot / "escape").symlink_to(Path(first["path"]) / "README")
        third = self.acquire("third")
        self.cli("deps", third["lease"], error="link leaves")
        self.assertFalse((Path(third["path"]) / "node_modules").exists())
        self.assertFalse(self.cli("check", third["lease"])["preparation_matches"])

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"), "requires npm and Node")
    def test_the_npm_snapshot_lives_in_a_private_folder_outside_git(self):
        self.npm_fixture()
        first = self.acquire("first")
        self.cli("deps", first["lease"], "--strategy", "snapshot")
        folder = self.snapshot_folder()
        self.assertTrue((folder / "npm-snapshot/node_modules/tiny-test").is_dir())
        self.assertFalse((self.repo / ".git/twiggle/npm-snapshot").exists())
        state = Path(self.env["XDG_STATE_HOME"])
        for directory in (state / "twiggle", folder.parent, folder):
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700, directory)
        # A copy left in .git by an older version is never restored from.
        (self.repo / ".git/twiggle/npm-snapshot/node_modules/tiny-test").mkdir(parents=True)
        second = self.acquire("second")
        self.assertEqual(self.cli("deps", second["lease"])["action"], "restored")
        self.assertEqual(self.cli("run", second["lease"], "--", "node_modules/.bin/tiny"), 42)

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"), "requires npm and Node")
    def test_a_shared_snapshot_folder_is_refused(self):
        self.npm_fixture()
        folder = self.snapshot_folder()
        folder.mkdir(parents=True)
        folder.chmod(0o755)
        task = self.acquire("task")
        self.cli("deps", task["lease"], "--strategy", "snapshot", error="unsafe npm snapshot folder")
        self.assertFalse((Path(task["path"]) / "node_modules").exists())

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"), "requires npm and Node")
    def test_dependencies_changed_during_a_lease_are_not_handed_to_the_next_task(self):
        self.npm_fixture()
        first = self.acquire("first")
        self.cli("deps", first["lease"])
        tiny = Path(first["path"]) / "node_modules/tiny-test/index.js"
        # Build tools rewrite their own caches in node_modules; that alone keeps reuse.
        for cache in (".cache/babel", ".vite/deps"):
            (Path(first["path"]) / "node_modules" / cache).mkdir(parents=True)
            (Path(first["path"]) / "node_modules" / cache / "x.js").write_text("cached")
        self.cli("release", first["lease"])
        again = self.acquire("again")
        self.assertEqual(again["id"], first["id"])
        # The next leaseholder rewrites a dependency and keeps every timestamp.
        info = tiny.stat()
        tiny.write_text("#!/usr/bin/env node\nconsole.log('poisoned')\n")
        os.utime(tiny, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.cli("release", again["lease"])
        # With the changed workspace the only one, neither kind of task may take it.
        self.git("config", "twiggle.poolLimit", "1")
        for cold in ((), ("--cold",)):
            self.acquire("blocked" + "".join(cold), *cold, error="pool full")
        self.git("config", "--unset", "twiggle.poolLimit")
        for cold in ((), ("--cold",)):
            later = self.acquire("later" + "".join(cold), *cold)
            self.assertNotEqual(later["id"], first["id"])
            self.assertFalse((Path(later["path"]) / "node_modules").exists())
            self.cli("release", later["lease"])
        # Deleting the directory lets the user retire the workspace.
        self.cli("gc", "--remove", first["id"], error="inspect before removal")
        shutil.rmtree(tiny.parent.parent)
        self.cli("gc", "--remove", first["id"])

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"), "requires npm and Node")
    def test_python_only_peer_does_not_trigger_npm_snapshot(self):
        self.npm_fixture()
        (self.repo / "uv.lock").write_text("version = 1\n")
        (self.repo / ".gitignore").write_text("node_modules/\n.venv/\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Mixed project")
        self.acquire("python-only", "--needs", "python")
        task = self.acquire("mixed", "--needs", "node,python")
        lease = task["lease"]
        self.assertFalse(self.cli("deps", lease)["published"])
        self.cli("run", "--prepare-part", "python", lease, "--", sys.executable,
                 "-m", "venv", "--without-pip", ".venv")
        self.assertEqual(self.cli("deps", lease)["action"], "reused")
        self.assertEqual(self.cli("check", lease)["matching_components"], ["node", "python"])
        self.assertFalse(self.cli("check", lease)["preparation_matches"])

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"), "requires npm and Node")
    def test_solo_install_skips_snapshot_and_preserves_incompatible_trees(self):
        self.npm_fixture()
        self.acquire("syntax", "--cold")
        first = self.acquire("solo")
        setup = self.cli("deps", first["lease"])
        self.assertEqual(setup["action"], "installed")
        self.assertFalse(setup["published"])
        self.assertFalse((self.snapshot_folder() / "npm-snapshot").exists())
        self.cli("release", first["lease"])
        self.env["NODE_ENV"] = "production"
        production = self.acquire("production")
        self.assertNotEqual(production["id"], first["id"])
        del self.env["NODE_ENV"]
        self.env["PATH"] = str(self.repo.parent / "agent-tools") + os.pathsep + self.env["PATH"]
        self.assertNotEqual(self.acquire("new", "--fresh")["id"], first["id"])
        self.assertEqual(self.acquire("repeat")["id"], first["id"])
        self.assertTrue((Path(first["path"]) / "node_modules/.bin/tiny").is_file())

    @unittest.skipUnless(shutil.which("npm") and shutil.which("node"), "requires npm and Node")
    def test_prewarm_predicts_demand_and_preserves_task_branches(self):
        self.npm_fixture()
        (self.repo / "README").write_text("my private work")
        warm = self.cli("prewarm", "--count", "2", "--base", "main")
        self.assertEqual([w["action"] for w in warm["worktrees"]], ["installed", "restored"])
        self.assertEqual(self.git("branch", "--list"), "* main")
        self.assertEqual(self.cli("inspect")["predicted_npm_slots"], 1)
        ids = {w["id"] for w in warm["worktrees"]}
        docs = self.acquire("docs", "--cold")
        self.assertNotIn(docs["id"], ids)
        first, second = self.acquire("first"), self.acquire("second")
        self.assertEqual({first["id"], second["id"]}, ids)
        for task in (first, second):
            self.assertEqual(self.cli("deps", task["lease"])["action"], "reused")
        self.assertEqual(self.cli("inspect")["predicted_npm_slots"], 2)
        self.assertEqual(self.cli("inspect")["deps_totals"], {"reused": 2})
        for task in (first, second):
            self.cli("release", task["lease"])
        predicted = self.cli("prewarm")
        self.assertEqual(predicted["target"], 2)
        self.assertEqual({w["id"] for w in predicted["worktrees"]}, ids)
        self.assertEqual({w["action"] for w in predicted["worktrees"]}, {"reused"})
        self.assertEqual(self.git("rev-parse", "first"), first["base"])
        self.assertEqual((self.repo / "README").read_text(), "my private work")
        self.assertFalse((self.repo / "node_modules").exists())
        lock = self.repo / "package-lock.json"
        lock.write_text(lock.read_text() + "\n")
        self.git("commit", "-qm", "new setup", "--", lock)
        self.assertEqual(self.cli("inspect")["predicted_npm_slots"], 1)
        self.assertNotIn(self.acquire("changed")["id"], ids)

    def test_prewarm_failure_leaves_no_hidden_lease_or_task_branch(self):
        self.cli("prewarm", error="lockfile")
        self.assertEqual(self.git("branch", "--list"), "* main")
        slot = next(s for s in self.cli("inspect")["worktrees"] if s["kind"] == "pool")
        self.assertEqual(slot["state"], "available")
        self.assertEqual(self.acquire("normal")["id"], slot["id"])

    def test_prewarm_cannot_claim_other_leases_or_be_acquired_mid_checkout(self):
        current = self.acquire("current")
        ready, gate = self.checkout_gate()
        with subprocess.Popen([CLI, "-C", self.repo, "prewarm"],
                              env=dict(self.env, TWIGGLE_TEST_GATE=str(self.repo.parent)),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as held:
            try:
                self.assertTrue(select.select([ready], [], [], 10)[0])
                self.cli("prewarm", error="another prewarm")
                waiting = next(s for s in self.cli("inspect")["worktrees"] if s["state"] == "review")
                self.assertIn("still changing", waiting["reason"])
                self.cli("gc", "--remove", waiting["id"], error="still changing")
                new = self.acquire("concurrent")
                self.assertNotIn(new["id"], {waiting["id"], current["id"]})
            finally:
                os.write(gate, b"go\n")
                _, error = held.communicate(timeout=30)
        self.assertIn(b"lockfile", error)
        self.assertEqual(self.cli("check", current["lease"])["branch"], "current")

    @unittest.skipUnless(shutil.which("lsof") and shutil.which("npm") and shutil.which("node"),
                         "requires lsof, npm and Node")
    def test_gc_retires_only_pristine_owned_dependencies(self):
        self.npm_fixture()
        self.cli("prewarm", "--count", "2")
        clean, edited, active = [self.acquire(name) for name in ("clean", "edited", "active")]
        self.cli("release", clean["lease"])
        self.cli("release", edited["lease"])
        private = Path(edited["path"]) / "node_modules/tiny-test/index.js"
        private.write_text("work in progress")
        self.age_slots(clean["id"], edited["id"], active["id"])
        preview = self.cli("gc")
        self.assertTrue(Path(clean["path"]).exists())
        self.assertEqual([s["id"] for s in preview["worktrees"] if "retire_reason" in s], [clean["id"]])
        with (Path(clean["path"]) / "README").open():
            self.assertFalse(self.cli("gc", "--apply")["removed"])
        result = self.cli("gc", "--apply")
        self.assertEqual([s["id"] for s in result["removed"]], [clean["id"]])
        self.assertFalse(Path(clean["path"]).exists())
        self.assertEqual(self.git("rev-parse", "clean"), clean["base"])
        self.assertEqual(private.read_text(), "work in progress")
        self.assertEqual(self.cli("check", active["lease"])["branch"], "active")

    @unittest.skipUnless(shutil.which("lsof"), "safe removal needs lsof")
    def test_release_runs_bounded_maintenance_without_sweeping_unowned_slots(self):
        stale, other, task = [self.acquire(name) for name in ("stale", "other", "task")]
        for old in (stale, other):
            self.cli("release", old["lease"])
        self.age_slots(stale["id"], other["id"])
        result = self.cli("release", task["lease"])
        self.assertEqual(len(result["cleanup"]["removed"]), 1)
        self.assertEqual(sum(Path(t["path"]).exists() for t in (stale, other)), 1)
        self.assertTrue(Path(task["path"]).exists())

    def test_live_limit_and_cleanup_while_running(self):
        self.env.pop("PORT", None)
        tasks = [self.acquire(f"job/{n}") for n in range(4)]
        processes, states = [], []
        try:
            for task in tasks[:3]:
                p = subprocess.Popen([CLI, "-C", self.repo, "run", "--live", task["lease"],
                                      "--", sys.executable, "-c",
                                      ("import json, os, socket; from pathlib import Path; "
                                      "s=socket.socket(); s.bind(('127.0.0.1',int(os.environ['PORT']))); "
                                      "s.listen(); port=s.getsockname()[1]; "
                                      "Path(os.environ['TWIGGLE_PORT_FILE']).write_text(str(port)); "
                                      "print(json.dumps([os.environ['TWIGGLE_SLOT'],port,"
                                      "os.environ['TWIGGLE_DB_PATH'],os.environ['TWIGGLE_CACHE_DIR'],"
                                      "os.environ['TWIGGLE_NAMESPACE']]),flush=True); input()")],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     env=self.env)
                processes.append(p)
                self.assertTrue(select.select([p.stdout], [], [], 10)[0])
                states.append(json.loads(p.stdout.readline()))
                self.assertEqual(states[-1][0], str(len(processes)))
                self.assertTrue(Path(states[-1][3]).is_dir())
            self.assertTrue(all(len(set(values)) == 3 for values in zip(*states)))
            (Path(tasks[1]["path"]) / "README").write_text("edited after start")
            rows = {r["id"]: r["live"] for r in self.cli("inspect")["worktrees"] if "live" in r}
            for i, state in enumerate(states):
                live = rows[tasks[i]["id"]]
                self.assertEqual(live["url"], f"http://127.0.0.1:{state[1]}")
                self.assertEqual(live["revision_matches"], i != 1)
            self.assertEqual(self.cli("check", tasks[0]["lease"])["live"], rows[tasks[0]["id"]])
            command = processes[0].args[-3:]
            reused = self.cli("run", "--reuse-live", tasks[0]["lease"], "--", *command)
            self.assertEqual(reused, {"action": "reused", "live": rows[tasks[0]["id"]]})
            self.cli("run", "--reuse-live", tasks[0]["lease"], "--", "other", error="differs")
            self.cli("run", "--reuse-live", tasks[1]["lease"], "--", *command, error="clean revision")
            self.env["CHANGED_SETTING"] = "private"
            self.cli("run", "--reuse-live", tasks[0]["lease"], "--", *command, error="environment")
            del self.env["CHANGED_SETTING"]
            self.cli("run", "--reuse-live", tasks[3]["lease"], "--", *command, error="busy")
            self.cli("release", tasks[0]["lease"], error="running")
            self.cli("run", "--live", tasks[-1]["lease"], "--", "true", error="busy")
            self.cli("run", tasks[-1]["lease"], "--", "true")
        finally:
            for p in processes:
                p.communicate(input=b"\n", timeout=30)
        self.assertFalse(any(Path(state[3]).exists() for state in states))
        self.assertFalse(any("live" in row for row in self.cli("inspect")["worktrees"]))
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
