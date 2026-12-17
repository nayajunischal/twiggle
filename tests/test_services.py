"""Service lifetimes and refusals, without requiring Docker in the unit suite."""

import json
import select
import subprocess
import sys
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import services
from discovery import Refused
from registry import Registry, reserve, write_json


class ServiceCommands(RepoCase):
    def test_only_explicit_managed_live_commands_can_request_services(self):
        self.env.update(TWIGGLE_POSTGRES_URL="private", TWIGGLE_REDIS_URL="private",
                        DOCKER_HOST="tcp://remote.invalid:2375")
        self.env.pop("DOCKER_CONTEXT", None)
        lease = self.acquire("task")["lease"]
        self.cli("run", "--services", "postgres", lease, "--", "true", error="requires --live")
        self.cli("run", "--live", "--services", "other", lease, "--", "true", error="expected postgres")
        self.cli("run", "--live", "--services", "postgres", lease, "--", "true", error="local Docker")
        for flags in ([], ["--live"]):
            result = self.cli("run", *flags, lease, "--", sys.executable, "-c",
                              "import os; print(int('TWIGGLE_POSTGRES_URL' in os.environ "
                              "or 'TWIGGLE_REDIS_URL' in os.environ))")
            self.assertEqual(result, 0)
        self.assertFalse(self.cli("status", "--json")["services"]["pools"])
        borrowed = self.acquire("borrowed", "--handoff")
        self.cli("run", "--live", "--services", "redis", borrowed["lease"], "--", "true",
                 error="managed pool")
        self.cli("release", borrowed["lease"])

    def test_hold_is_lazy_exclusive_and_does_not_take_a_live_slot(self):
        with subprocess.Popen([CLI, "-C", self.repo, "services", "hold"], env=self.env, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 10)[0])
                self.assertTrue(json.loads(proc.stdout.readline())["held"])
                self.cli("services", "hold", error="already active")
                status = self.cli("status", "--json")
                self.assertEqual(status["services"], {"held": True, "pools": {}})
                self.assertEqual(status["live"], 0)
            finally:
                proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(self.cli("services", "gc"), {"held": False, "pools": {}})


class ServiceRecovery(RepoCase):
    def setUp(self):
        super().setUp()
        self.reg = Registry(self.repo)
        self.key = self.acquire("active")["id"]
        self.pool = services.Pool(self.reg, "postgres", "unix:///local")
        self.user = "tw" + "a" * 24
        self.state = {"host": self.pool.host, "token": "b" * 32, "image": "sha256:" + "c" * 64,
                      "id": "d" * 64, "users": {self.key: self.user}}
        write_json(self.pool.file, self.state)

    def test_unknown_container_or_changed_engine_keeps_the_journal(self):
        status = self.cli("status", "--json")["services"]
        self.assertEqual(status["pools"]["postgres"]["users"], 1)
        self.assertNotIn(self.user, json.dumps(status))
        self.assertIn("services gc", " ".join(self.cli("doctor", "--json")["issues"]))
        with patch.object(services, "endpoint", return_value="unix:///other"), patch.object(services, "docker") as docker:
            with self.assertRaisesRegex(Refused, "endpoint changed"):
                services.collect(self.reg)
            docker.assert_not_called()
        with self.pool.locked():
            row = {"Name": "/" + self.pool.name, "Id": self.state["id"], "Image": self.state["image"],
                   "Config": {"Labels": {services.LABEL: self.pool.owner}}}
            for change in ({"Id": "0" * 64}, {"Config": {"Labels": {}}}, {"Image": "other"}):
                answers = [row["Id"], json.dumps([{**row, **change}])]
                with patch.object(self.pool, "call", side_effect=answers), self.assertRaisesRegex(Refused, "ownership"):
                    self.pool.sweep()
        self.assertEqual(json.loads(self.pool.file.read_text()), self.state)

    def test_failed_setup_rolls_back_only_the_new_login(self):
        other = self.acquire("other")["id"]
        env = {"TWIGGLE_NAMESPACE": "tw" + "f" * 24}
        with reserve(self.reg.command_lock(self.key)), reserve(self.reg.command_lock(other)), \
                patch.object(self.pool, "call", return_value=self.state["image"]), \
                patch.object(self.pool, "inspect", return_value={
                    "State": {"Running": True},
                    "NetworkSettings": {"Ports": {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "1234"}]}},
                }), patch.object(self.pool, "provision", side_effect=Refused("setup failed")), \
                patch.object(self.pool, "revoke") as revoke:
            with self.assertRaisesRegex(Refused, "setup failed"), self.pool.use(other, env):
                self.fail("must not start the app")
            revoke.assert_called_once_with(env["TWIGGLE_NAMESPACE"])
            self.assertEqual(json.loads(self.pool.file.read_text()), self.state)
            self.assertNotIn("TWIGGLE_POSTGRES_URL", env)

    def test_changed_image_cannot_redirect_an_active_pool(self):
        with reserve(self.reg.command_lock(self.key)), patch.object(self.pool, "call", return_value="new-image"):
            with self.assertRaisesRegex(Refused, "image changed"), self.pool.use("a" * 16, {"TWIGGLE_NAMESPACE": self.user}):
                self.fail("unexpected reuse")
            self.assertEqual(json.loads(self.pool.file.read_text()), self.state)

    def test_expiry_rechecks_new_users_and_new_idle_window_under_engine_lock(self):
        expired = dict(self.state, users={}, launches=2, idle_since=1)
        with reserve(self.reg.home / "services.hold"), reserve(self.reg.command_lock(self.key)), \
                patch.object(services.time, "time", return_value=120), \
                patch.object(services, "budget", return_value={
                    "pressure": {"memory": False, "cpu": False, "disk": False}, "scheduled_limit": 3}), \
                patch.object(services, "docker") as docker:
            for replacement in (self.state, dict(expired, idle_since=119)):
                write_json(self.pool.file, expired)

                def renew(state=replacement):
                    write_json(self.pool.file, state)
                    return self.pool.host

                with patch.object(services, "endpoint", side_effect=renew) as endpoint:
                    services.expire_idle(self.reg, 60)
                    endpoint.assert_called_once()
                docker.assert_not_called()
                self.assertEqual(json.loads(self.pool.file.read_text()), replacement)

    def test_pressure_retires_an_empty_held_engine_without_extending_for_predicted_demand(self):
        write_json(self.pool.file, dict(self.state, users={}, launches=2, idle_since=114))
        with reserve(self.reg.home / "services.hold"), patch.object(services.time, "time", return_value=120), \
                patch.object(services, "budget", return_value={
                    "pressure": {"memory": True, "cpu": False, "disk": False}, "scheduled_limit": 2}), \
                patch.object(services, "incoming_batch", return_value=True) as forecast, \
                patch.object(services, "endpoint", return_value=self.pool.host), \
                patch.object(services.Pool, "call", return_value="") as lookup:
            services.expire_idle(self.reg, 60)
        forecast.assert_not_called()
        lookup.assert_called_once_with("ps", "-aq", "--no-trunc", "--filter", "id=" + self.state["id"])
        self.assertFalse(self.pool.file.exists())
