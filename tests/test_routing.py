"""Application routing on disposable leases. No Docker client or engine needed."""

import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import guardian
import provisioning
import routing
import twiggle
from discovery import Refused
from registry import Registry, reserve

LOCAL = ["APP_PORT=port", "APP_DB=sqlite", "APP_CACHE_DIR=cache"]
JOBS = ["WEB_PORT=port", "DATABASE_URL=postgres", "REDIS_URL=redis", "CACHE_PREFIX=prefix",
        "CELERY_BROKER_URL=broker", "CELERY_RESULT_BACKEND=results", "WORKER_QUEUE=queue",
        "BROKER_PREFIX=prefix", "RESULT_PREFIX=prefix"]


class Routes(RepoCase):
    def setUp(self):
        super().setUp()
        self.home = self.repo / ".git/twiggle"
        self.git("rm", "-q", "package.json", "package-lock.json")
        self.git("commit", "-qm", "service-free fixture")

    def test_local_only_atomic_profile_and_read_only_plan(self):
        self.cli("routes", "show", "web", error="missing")
        self.assertFalse(self.home.exists())
        self.cli("routes", "set", "web", *JOBS)
        self.assertEqual(self.git("status", "--porcelain", "--ignored"), "")
        self.assertFalse((self.home / "registry.json").exists())
        first = {f.name: f.read_bytes() for f in self.home.iterdir()}
        flags = ["preflight", "--level", "full", "--routes", "web", "--services", "postgres,redis,queue"]
        shared = self.cli(*flags, "--shared", "queue", "--json")
        self.assertEqual(shared["services"]["queue"], "shared")
        self.assertEqual(shared["decision"], "defer_live")
        report = self.cli(*flags, "--isolated", "--json")
        self.assertEqual(report["routing"]["verification"], "required_at_launch")
        self.assertEqual(report["services"]["queue"], "declared_isolated")
        self.assertNotIn("DATABASE_URL", json.dumps(report))
        self.cli("preflight", "--level", "preview", "--routes", "web", "--services", "redis", error="match")
        self.assertEqual(first, {f.name: f.read_bytes() for f in self.home.iterdir()})
        self.cli("routes", "remove", "web")
        self.cli("routes", "show", "web", error="missing")

    def test_invalid_updates_and_links_preserve_previous_data(self):
        self.cli("routes", "set", "app", *LOCAL)
        path = self.home / "routes-app.json"
        before = path.read_bytes()
        for setting in ("PATH=sqlite", "TWIGGLE_DB_PATH=sqlite", "APP_PORT=port", "X_DB=secret"):
            self.cli("routes", "set", "app", *LOCAL, setting, error="unsupported")
        self.cli("routes", "set", "app", *LOCAL, "WORKER_QUEUE=queue", error="together")
        self.cli("routes", "set", "app", *LOCAL, "REDIS_URL=redis", error="prefix")
        self.cli("routes", "set", "../other", *LOCAL, error="profile name")
        self.assertEqual(path.read_bytes(), before)
        link = self.home / "routes-other.json"
        link.symlink_to(path)
        for command in (["show", "other"], ["remove", "other"], ["set", "other", *LOCAL]):
            self.cli("routes", *command, error="unreadable")
        self.assertTrue(link.is_symlink())
        self.assertEqual(path.read_bytes(), before)

    def test_queue_requires_explicit_engines_profile_and_confirmation(self):
        self.cli("routes", "set", "jobs", *JOBS)
        task = self.acquire("task")
        lease = task["lease"]
        live = ["run", "--level", "full", "--services", "postgres,redis,queue"]
        launch = [lease, "--", "touch", "started"]
        self.cli(*live, "--isolated", *launch, error="require --routes")
        self.cli(*live, "--routes", "jobs", *launch, error="--route-check")
        self.cli(*live, "--routes", "jobs", "--route-check", "probe", *launch, error="--isolated")
        self.cli("run", "--level", "test", "--routes", "jobs", "--route-check", "probe", *launch,
                 error="--level preview or full")
        self.assertFalse((Path(task["path"]) / "started").exists())
        self.assertFalse(list(self.home.glob("live-*.lock")))
        self.assertFalse(list(self.home.glob("service-*")))

    def test_shared_engines_have_distinct_authorities_queues_and_key_spaces(self):
        mapping = routing.profile(JOBS)
        children = []
        for name in ("first", "second"):
            env = {"TWIGGLE_NAMESPACE": name, "TWIGGLE_PORT_FILE": "port", "TWIGGLE_CACHE_DIR": "cache",
                   "TWIGGLE_DB_PATH": "db", "TWIGGLE_POSTGRES_URL": f"postgresql://{name}:pw@127.0.0.1:1234/{name}",
                   "TWIGGLE_REDIS_URL": f"redis://{name}:pw@127.0.0.1:4567",
                   "DATABASE_URL": "private", "PORT": "8123", "PGHOST": "private", "OTHER_URL": "private"}
            child = routing.application(env, mapping)
            self.assertNotIn("private", child.values())
            self.assertEqual(child["PORT"], child["WEB_PORT"])
            self.assertEqual(child["WEB_PORT"], "0")
            self.assertEqual(child["DATABASE_URL"], env["TWIGGLE_POSTGRES_URL"])
            self.assertEqual(child["CELERY_BROKER_URL"], child["REDIS_URL"] + "/0")
            self.assertEqual(child["CELERY_RESULT_BACKEND"], child["REDIS_URL"] + "/1")
            for key in ("CACHE_PREFIX", "BROKER_PREFIX", "RESULT_PREFIX"):
                self.assertEqual(child[key], child["WORKER_QUEUE"] + ":")
            children.append(child)
        for key in mapping.keys() - {"WEB_PORT"}:
            self.assertNotEqual(children[0][key], children[1][key])
        del env["TWIGGLE_REDIS_URL"]
        with self.assertRaisesRegex(Refused, "missing assigned"):
            routing.application(env, mapping)

    def test_failed_settings_probe_returns_both_engine_logins_without_starting_app(self):
        self.cli("routes", "set", "jobs", *JOBS)
        task = self.acquire("jobs")
        path = Path(task["path"])
        probe = path / "probe"
        probe.write_text("#!/usr/bin/env python3\nimport os,json\n"
                         "assert os.environ['CELERY_BROKER_URL'] == os.environ['REDIS_URL'] + '/0'\n"
                         "print(json.dumps({'DATABASE_URL':os.environ['DATABASE_URL'],'WORKER_QUEUE':'shared'}))\n")
        probe.chmod(0o700)
        reg = Registry(self.repo)
        events = []

        @contextmanager
        def mock_use(pool, key, env):
            events.append("enter " + pool.kind)
            env[f"TWIGGLE_{pool.kind.upper()}_URL"] = f"{pool.kind}://test:private@127.0.0.1:1234"
            try:
                yield
            finally:
                events.append("leave " + pool.kind)

        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as controller, os.fdopen(writer, "wb"), \
                reserve(reg.command_lock(task["id"])) as running, reserve(self.home / "live-1.lock") as permit, \
                patch.object(guardian.services, "endpoint", return_value="unix:///fixture"), \
                patch.object(guardian.services.Pool, "use", mock_use), patch.object(guardian.signal, "signal"):
            request = {"root": str(self.repo), "key": task["id"], "lease": task["lease"],
                       "number": 1, "permit": os.dup(permit.fileno()), "running": running.fileno(),
                       "command": ["touch", "started"], "timings": False, "launch": "fixture",
                       "routes": "jobs", "mapping": routing.profile(JOBS), "services": ["postgres", "redis"],
                       "route_check": str(probe), "route_identity": routing.identity(probe)}
            with self.assertRaisesRegex(Refused, "settings differ") as caught:
                guardian.watch(controller, request)
        self.assertEqual(events, ["enter redis", "enter postgres", "leave postgres", "leave redis"])
        self.assertNotIn("private", str(caught.exception))
        self.assertFalse((path / "started").exists())
        self.assertFalse(list(self.home.glob("run-*")))
        self.assertFalse(self.cli("check", task["lease"])["running"])

    def test_real_guardian_refuses_ignored_settings_then_launches_and_cleans_up(self):
        self.cli("routes", "set", "web", *LOCAL)
        task = self.acquire("check")
        root = Path(task["path"])
        check = root / "probe"
        command = ["twiggle", "-C", str(self.repo), "run", "--level", "preview", "--services", "none",
                   "--routes", "web", "--route-check", "./probe", task["lease"], "--", sys.executable,
                   "-c", ("import os,pathlib; assert os.environ['APP_PORT']=='0'; "
                          "assert 'DATABASE_URL' not in os.environ; pathlib.Path('ran').touch()")]
        check.write_text("#!/usr/bin/env python3\nimport sys\nprint('private', file=sys.stderr)\n"
                         "print('{\"APP_DB\":\"private\"}')\n")
        check.chmod(0o700)
        resources = {"pressure": {"memory": False, "cpu": False, "disk": False}}
        with patch.object(sys, "argv", command), patch.dict(os.environ, PORT="9999", DATABASE_URL="private"), \
                patch.object(provisioning, "budget", return_value=resources):
            original = subprocess.Popen
            with tempfile.TemporaryFile() as errors:
                def capture(*args, **kwargs):
                    if any("guardian.py" in str(arg) for arg in args[0]):
                        kwargs["stderr"] = errors
                    return original(*args, **kwargs)

                with patch.object(subprocess, "Popen", side_effect=capture):
                    self.assertEqual(twiggle.main(), 1)
                errors.seek(0)
                message = errors.read()
                self.assertIn(b"settings differ", message)
                self.assertNotIn(b"private", message)
            self.assertFalse((root / "ran").exists())
            self.assertFalse(self.cli("check", task["lease"])["running"])
            self.assertFalse(list(self.home.glob("run-*")))
            check.write_text("#!/usr/bin/env python3\nimport json,os\n"
                             "print(json.dumps({k:os.environ[k] for k in ('APP_DB','APP_PORT','APP_CACHE_DIR')}))\n")
            self.assertEqual(twiggle.main(), 0)
        self.assertTrue((root / "ran").exists())
        self.assertFalse(list(self.home.glob("run-*")))
        for file in self.home.glob("live-*.lock"):
            self.assertNotIn("private", file.read_text())
        (root / "ran").unlink()
        check.unlink()
        self.cli("release", task["lease"])
