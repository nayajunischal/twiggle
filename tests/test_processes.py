"""Real local listeners and live launch recovery, entirely inside disposable repos."""

import json
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

from test_twiggle import CLI, RepoCase

SERVER = """
import json, os, pathlib, signal, socket, sys
server = socket.socket()
server.bind(("127.0.0.1", 0))
server.listen()
port = server.getsockname()[1]
if "TWIGGLE_PORT_FILE" in os.environ:
    pathlib.Path(os.environ["TWIGGLE_PORT_FILE"]).write_text(str(port))
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
print(json.dumps([os.getpid(), port]), flush=True)
sys.stdin.read()
"""


class Lifecycle(RepoCase):
    @contextmanager
    def server(self, cwd, *prefix, wrapped=False):
        command = [sys.executable, "-c", SERVER, "secret-flag"]
        if wrapped:
            command = [sys.executable, "-c", "import subprocess, sys; subprocess.run(sys.argv[1:])", *command]
        with subprocess.Popen([*prefix, *command], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              env=dict(self.env, PRIVATE_SETTING="private-value"), text=True) as proc:
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 15)[0])
                pid, port = json.loads(proc.stdout.readline())
                yield proc, pid, port
            finally:
                proc.communicate(timeout=12)

    @unittest.skipUnless(shutil.which("lsof"), "listener detection requires lsof")
    def test_unmanaged_nested_and_outside_listeners_are_private_and_block_switches(self):
        folder = self.repo / "example with spaces"
        folder.mkdir()
        with self.server(folder) as (proc, pid, port), self.server(self.repo.parent) as (_, outside, other):
            report = self.cli("status", "--json", "--disk", "--port", str(port))
            usage = report["usage"]
            self.assertEqual(usage["scan"], "ok")
            self.assertTrue(usage["port"]["listening"])
            self.assertGreater(report["worktrees"][0]["allocated_kib"], 0)
            self.assertGreater(usage["disk_free_kib"], 0)
            self.assertEqual([p["pid"] for p in usage["processes"]], [pid])
            item = usage["processes"][0]
            self.assertEqual((item["path"], item["cwd"]), (str(self.repo), str(folder)))
            self.assertFalse(item["managed"])
            self.assertIsNone(item["owner"])
            self.assertGreater(item["rss_kib"], 0)
            self.assertGreaterEqual(item["cpu_pct"], 0)
            self.assertIn({"host": "127.0.0.1", "port": port}, item["listeners"])
            status = self.cli("status", "--json", "--port", str(other))["usage"]
            self.assertTrue(status["port"]["listening"])
            self.assertNotIn(outside, [p["pid"] for p in status["processes"]])
            self.assertNotIn("secret-flag", json.dumps(report))
            self.assertNotIn("private-value", json.dumps(report))
            issues = self.cli("doctor", "--json")["issues"]
            self.assertTrue(any("unmanaged" in s for s in issues), issues)
            self.assertFalse((self.repo / ".git/twiggle").exists())
            self.cli("acquire", "loan", "--owner", "test", "--handoff", error="TCP listener")
            self.assertEqual(self.git("branch", "--show-current"), "main")
            self.assertIsNone(proc.poll())

    @unittest.skipUnless(shutil.which("lsof"), "listener detection requires lsof")
    def test_listener_keeps_reserved_or_detached_worktree_out_of_rotation(self):
        task = self.acquire("first")
        with self.server(task["path"]):
            self.cli("stop", task["lease"], error="no supervised")
            self.cli("release", task["lease"], error="TCP listener")
            self.assertEqual(self.cli("check", task["lease"])["branch"], "first")
        self.cli("release", task["lease"])
        with self.server(task["path"]) as (proc, _, _):
            status = self.cli("status", "--json")
            self.assertEqual(status["available"], 0)
            self.assertEqual(status["worktrees"][0]["state"], "review")
            second = self.acquire("second")
            self.assertNotEqual(second["path"], task["path"])
            self.assertIsNone(proc.poll())
        self.assertEqual(self.acquire("third")["path"], task["path"])

    @unittest.skipUnless(shutil.which("lsof"), "listener detection requires lsof")
    def test_stop_targets_only_its_private_group_and_never_releases_on_cancellation(self):
        task = self.cli("start", "codex", "preview", "--reserve-only")
        handle = task["session"]
        other = self.acquire("peer")
        with self.server(task["path"]) as (unmanaged, sibling, _), self.server(
            self.repo, CLI, "run", "--live", "--release-on-success", handle, "--", wrapped=True
        ) as (proc, pid, port):
            report = self.cli("status", "--json", "--disk")
            by_pid = {p["pid"]: p for p in report["usage"]["processes"]}
            live = self.cli("check", handle)["live"]
            self.assertNotEqual(live["pid"], pid)
            self.assertTrue(by_pid[pid]["managed"])
            self.assertTrue(by_pid[live["pid"]]["managed"])
            self.assertTrue(by_pid[pid]["owner"].startswith("codex:"))
            self.assertFalse(by_pid[sibling]["managed"])
            self.assertIsNone(by_pid[sibling]["owner"])
            usage = report["usage"]
            self.assertEqual(usage["unmanaged"]["rss_kib"], by_pid[sibling]["rss_kib"])
            self.assertEqual(usage["managed"]["rss_kib"], by_pid[pid]["rss_kib"] + by_pid[live["pid"]]["rss_kib"])
            self.assertEqual(usage["pool_allocated_kib"],
                             sum(w["allocated_kib"] for w in report["worktrees"] if w["kind"] == "pool"))
            self.assertNotIn(handle, json.dumps(report))
            self.cli("stop", other["lease"], error="no supervised")
            self.assertEqual(self.cli("stop", handle)["action"], "stop_requested")
            self.assertEqual(proc.wait(timeout=8), 143)
            self.assertTrue(select.select([proc.stdout], [], [], 30)[0])
            self.assertEqual(proc.stdout.read(), "")
            self.assertIsNone(unmanaged.poll())
            self.assertFalse(self.cli("status", "--json", "--port", str(port))["usage"]["port"]["listening"])
        self.assertFalse(self.cli("check", handle)["running"])
        self.cli("release", handle)
        self.cli("stop", handle, error="expired")

    def test_orphan_grace_protects_launch_then_reclaims_permit_and_temp_state(self):
        task = self.acquire("lost")
        token = task["lease"]
        with self.server(self.repo, CLI, "run", "--live", "--orphan-grace", "3", token, "--") as (proc, _, port):
            reg = self.repo / ".git/twiggle"
            state, = reg.glob("run-*")
            proc.kill()
            proc.wait(timeout=30)
            deadline = time.monotonic() + 2.5
            while self.cli("check", token)["live"]["state"] != "orphaned":
                self.assertLess(time.monotonic(), deadline)
            self.cli("release", token, error="still running")
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                pass
            self.assertTrue(select.select([proc.stdout], [], [], 8)[0])
            self.assertEqual(proc.stdout.read(), "")
            self.assertFalse(state.exists())
            self.assertFalse(self.cli("check", token)["running"])
        self.cli("release", token)

    def test_borrowed_and_unsupervised_commands_cannot_be_stopped(self):
        lease = self.acquire("borrow", "--handoff")["lease"]
        self.cli("run", "--live", "--orphan-grace", "1", lease, "--", "true", error="managed pool")
        self.cli("run", "--orphan-grace", "1", lease, "--", "true", error="requires a live")
        for flags in ([], ["--live"]):
            with self.server(self.repo, CLI, "run", *flags, lease, "--") as (proc, _, _):
                self.cli("stop", lease, error="no supervised")
                self.assertIsNone(proc.poll())
        self.cli("release", lease)

    def test_dead_guardian_cannot_authorize_stop_or_preview_reuse(self):
        task = self.acquire("guard")
        lease = task["lease"]
        with self.server(self.repo, CLI, "run", "--live", lease, "--") as (proc, _, _):
            live = self.cli("check", lease)["live"]
            os.kill(live["guardian_pid"], signal.SIGKILL)
            proc.wait(timeout=30)
            self.assertEqual(self.cli("check", lease)["live"]["state"], "unattended")
            self.cli("stop", lease, error="no supervised")
            self.cli("release", lease, error="still running")
            self.env.update(PRIVATE_SETTING="private-value")
            self.cli("run", "--reuse-live", lease, "--", sys.executable, "-c", SERVER, "secret-flag",
                     error="no ready preview")
        self.cli("release", lease)

    def test_failed_probe_reports_unknown_instead_of_free(self):
        binary = self.repo.parent / "lsof"
        binary.write_text("#!/bin/sh\nexit 2\n")
        binary.chmod(0o755)
        self.env["PATH"] = str(binary.parent) + os.pathsep + self.env["PATH"]
        self.env["TWIGGLE_LISTENER_SCAN"] = "lsof"  # Linux otherwise reads /proc directly.
        self.cli("status", "--port", "65536", error="TCP port")
        report = self.cli("status", "--json", "--port", "4310")["usage"]
        self.assertIsNone(report["port"]["listening"])
        self.assertIn("lsof", report["scan"])
        task = self.acquire("first")
        self.cli("release", task["lease"], error="lsof")
        self.assertEqual(self.cli("check", task["lease"])["branch"], "first")


class ProcListenerScan(unittest.TestCase):
    """The Linux /proc scan must agree with lsof, which remains the portable fallback."""

    def setUp(self):
        sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
        import processes
        self.processes = processes

    def test_endpoints_render_like_lsof(self):
        endpoint = self.processes.endpoint
        self.assertEqual(endpoint("0100007F:0BB8"), ("127.0.0.1", 3000))
        self.assertEqual(endpoint("00000000:1F90"), ("*", 8080))
        self.assertEqual(endpoint("00000000000000000000000001000000:0050"), ("[::1]", 80))
        self.assertEqual(endpoint("00000000000000000000000000000000:0050"), ("*", 80))
        self.assertEqual(endpoint("0000000000000000FFFF00000100007F:0050"), ("127.0.0.1", 80))
        with self.assertRaises(ValueError):
            endpoint("0100:0050")

    @unittest.skipUnless(sys.platform.startswith("linux") and os.path.isfile("/proc/net/tcp")
                         and shutil.which("lsof"), "compares /proc with lsof on Linux")
    def test_proc_scan_matches_lsof(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            port = server.getsockname()[1]
            sockets, dirs, complete = self.processes.proc_scan()
            if not complete:
                # Some hosts run an uninspectable process (for example a container's
                # init) beside a listener with no visible owner. Compare this
                # process alone; listeners() then falls back to lsof as a whole.
                from unittest.mock import patch
                real = os.listdir
                with patch.object(self.processes.os, "listdir", side_effect=lambda path: (
                        [str(os.getpid())] if str(path) == "/proc" else real(path))):
                    sockets, dirs, complete = self.processes.proc_scan()
            self.assertTrue(complete)
            env = dict(os.environ)
            os.environ["TWIGGLE_LISTENER_SCAN"] = "lsof"
            try:
                slow = self.processes.listeners()
            finally:
                os.environ.clear()
                os.environ.update(env)
        self.assertIn(("127.0.0.1", port), sockets[os.getpid()])
        self.assertEqual(sockets[os.getpid()], slow[0][os.getpid()])
        self.assertEqual(dirs[os.getpid()], slow[1][os.getpid()])

    @unittest.skipUnless(sys.platform.startswith("linux") and os.path.isfile("/proc/net/tcp"),
                         "exercises the Linux /proc scan")
    def test_incomplete_proc_scan_never_clears_a_checkout(self):
        from unittest.mock import patch
        processes = self.processes
        real_readlink, real_listdir = os.readlink, os.listdir
        me = f"/proc/{os.getpid()}"

        def denied_cwd(path, *args, **kwargs):
            if str(path) == me + "/cwd":
                raise PermissionError(path)
            return real_readlink(path, *args, **kwargs)

        def denied_fds(path, *args, **kwargs):
            if str(path) == me + "/fd":
                raise PermissionError(path)
            return real_listdir(path, *args, **kwargs)

        def hidden_owner(path, *args, **kwargs):
            if str(path).startswith(me + "/fd/"):
                return "anon_inode:[eventfd]"  # Our socket becomes unattributable.
            return real_readlink(path, *args, **kwargs)

        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            def owner_elsewhere(path, *args, **kwargs):
                if str(path).startswith("/proc/") and not str(path).startswith(me):
                    return "pipe:[1]"  # Every other process is inspected and holds no listener.
                return hidden_owner(path, *args, **kwargs)

            # Every process inspected, owner outside this namespace: omitted, as lsof does.
            with patch.object(processes.os, "readlink", side_effect=owner_elsewhere), \
                    patch.object(processes.os, "listdir",
                                 side_effect=lambda p: ["1"] if str(p).endswith("/fd") else real_listdir(p)):
                sockets, _, complete = processes.proc_scan()
                self.assertTrue(complete)
                self.assertNotIn(os.getpid(), sockets)
            for name, target, fake in (("cwd", "readlink", denied_cwd), ("fds", "listdir", denied_fds)):
                with self.subTest(name), patch.object(processes.os, target, side_effect=fake):
                    _, _, complete = processes.proc_scan()
                    self.assertFalse(complete)
                    with patch.object(processes.shutil, "which", return_value=None), \
                            self.assertRaisesRegex(processes.Refused, "incomplete"):
                        processes.listeners()
                    if shutil.which("lsof"):
                        sockets, dirs = processes.listeners()  # Falls back to lsof.
                        self.assertIn(os.getpid(), sockets)
                        self.assertEqual(dirs[os.getpid()], Path.cwd())

    def test_lsof_fallback_refuses_a_live_listener_without_a_directory(self):
        from unittest.mock import patch
        processes = self.processes
        me = os.getpid()
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        listen = f"p{me}\0n127.0.0.1:4000\0\np{gone.pid}\0n127.0.0.1:4001\0".encode()
        calls = []

        def fake_probe(*args, empty=False):
            calls.append(args)
            return listen if "-iTCP" in args else b""  # No working directory for anyone.

        with patch.object(processes, "proc_available", return_value=False), \
                patch.object(processes, "probe", side_effect=fake_probe):
            with self.assertRaisesRegex(processes.Refused, f"incomplete.*PID {me}"):
                processes.listeners()
            self.assertEqual(len(calls), 3)  # One listener scan, then cwd twice.
            # Exited processes are no longer listeners; their sockets are dropped.
            listen = f"p{gone.pid}\0n127.0.0.1:4001\0".encode()
            self.assertEqual(processes.listeners(), ({}, {}))
            # A directory found on the rescan is used.
            listen = f"p{me}\0n127.0.0.1:4000\0".encode()
            answers = iter([b"", f"p{me}\0n{Path.cwd()}\0".encode()])
            with patch.object(processes, "probe",
                              side_effect=lambda *a, empty=False: listen if "-iTCP" in a else next(answers)):
                sockets, dirs = processes.listeners()
            self.assertEqual(dirs, {me: Path.cwd()})
            self.assertEqual(sockets, {me: {("127.0.0.1", 4000)}})

    def test_lsof_fallback_keeps_listeners_proc_already_found(self):
        from unittest.mock import patch
        processes = self.processes
        me = os.getpid()
        found = {me: {("127.0.0.1", 4000)}}

        def fake_probe(*args, empty=False):
            return answers.pop(0)

        with patch.object(processes, "proc_available", return_value=True), \
                patch.object(processes, "proc_scan", return_value=(dict(found), {}, False)), \
                patch.object(processes.shutil, "which", return_value="/usr/bin/lsof"):
            # lsof omits the listener and cannot place it either: refuse.
            answers = [b"", b"", b""]
            with patch.object(processes, "probe", side_effect=fake_probe), \
                    patch.object(processes, "still_listening", return_value=True), \
                    self.assertRaisesRegex(processes.Refused, f"incomplete.*PID {me}"):
                processes.listeners()
            # lsof can read the directory /proc could not: the listener is attributed.
            answers = [b"", f"p{me}\0n{Path.cwd()}\0".encode()]
            with patch.object(processes, "probe", side_effect=fake_probe):
                self.assertEqual(processes.listeners(), (found, {me: Path.cwd()}))
            # The socket has closed since the /proc scan: nothing to protect.
            answers = [b"", b"", b""]
            with patch.object(processes, "probe", side_effect=fake_probe), \
                    patch.object(processes, "still_listening", return_value=False):
                self.assertEqual(processes.listeners(), ({}, {}))

    @unittest.skipUnless(sys.platform.startswith("linux") and os.path.isfile("/proc/net/tcp"),
                         "reads /proc")
    def test_still_listening_follows_the_socket(self):
        processes = self.processes
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen()
        if processes.listening_inodes() is None:
            self.skipTest("/proc/net/tcp unreadable")
        self.assertTrue(processes.still_listening(os.getpid()))
        server.close()
        self.assertFalse(processes.still_listening(os.getpid()))
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        self.assertFalse(processes.still_listening(gone.pid))

    def test_fallback_keeps_listeners_proc_attributed_when_lsof_omits_them(self):
        from unittest.mock import patch
        processes = self.processes
        inside, unknown = 4242, 4343
        checkout = Path("/work/checkout")
        scan = ({inside: {("127.0.0.1", 3000)}, unknown: {("127.0.0.1", 3001)}}, {inside: checkout}, False)
        # lsof reports only the PID /proc could not place, and places it elsewhere.
        answers = [f"p{unknown}\0n127.0.0.1:3001\0".encode(), f"p{unknown}\0n/elsewhere\0".encode()]
        with patch.object(processes, "proc_available", return_value=True), \
                patch.object(processes, "proc_scan", return_value=scan), \
                patch.object(processes.shutil, "which", return_value="/usr/bin/lsof"), \
                patch.object(processes, "probe", side_effect=lambda *a, empty=False: answers.pop(0)):
            sockets, dirs = processes.listeners()
        self.assertEqual(dirs, {inside: checkout, unknown: Path("/elsewhere")})
        self.assertIn(inside, sockets)
        self.assertIn("PID 4242", processes.blocked(checkout, sockets, dirs))
