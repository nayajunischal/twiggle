"""Opt-in local Docker pools. Share engines, never a login, database or queue."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import secrets
import select
import signal
import subprocess
import sys
import time
from contextlib import contextmanager

from discovery import Refused
from orchestration import LIVE_LIMIT, budget, idle_budget, incoming_batch
from registry import reserve, write_json

IMAGES = {"postgres": "postgres:17-bookworm", "redis": "redis:7-alpine"}
PORTS = {"postgres": 5432, "redis": 6379}
LABEL = "dev.twiggle.service"
HOST = "127.0.0.1"


def requested(text):
    parts = text.split(",")
    if not set(parts).issubset(IMAGES) or len(set(parts)) != len(parts):
        raise argparse.ArgumentTypeError("expected postgres, redis or postgres,redis")
    return sorted(parts)


def docker(*args, stdin=None, env=None):
    # Never echo a Docker command, inspect output or a failed SQL/ACL statement.
    try:
        result = subprocess.run(["docker", *args], input=stdin or "", env=env, text=True,
                                capture_output=True, timeout=45, check=False)
    except subprocess.TimeoutExpired as exc:
        raise Refused("local Docker request timed out; check services gc") from exc
    if result.returncode:
        raise Refused(f"Docker {args[0]} failed; check the local engine and service images")
    return result.stdout.strip()


def endpoint():
    host = os.environ.get("DOCKER_HOST")
    if not host or os.environ.get("DOCKER_CONTEXT"):
        host = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not host.startswith("unix:///"):
        raise Refused("shared services require a local Docker Unix socket")
    return host


def service_file(reg, kind):
    return reg.home / f"service-{kind}.json"


def held(reg):
    # Concurrent status/cleanup readers must not mistake another probe for a hold.
    try:
        with (reg.home / "services.hold").open() as stream:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False


def report(reg):
    """A read-only snapshot of reservations, not a Docker health check."""
    pools = {}
    for kind, image in IMAGES.items():
        try:
            state = json.loads(service_file(reg, kind).read_text())
        except FileNotFoundError:
            continue
        pools[kind] = {"image": image, "users": len(state["users"]),
                       "launches": state.get("launches", 0), "pending": "id" not in state}
        if "idle_since" in state:
            pools[kind]["idle_s"] = max(0, round(time.time() - state["idle_since"], 1))
    return {"held": held(reg), "pools": pools}


class Pool:
    """All changes to one service journal run under its own lock, outside the Git lock."""

    def __init__(self, reg, kind, host):
        self.reg = reg
        self.kind = kind
        self.file = service_file(reg, kind)
        self.host = host
        self.state = None
        self.env = dict(os.environ, DOCKER_HOST=host)
        self.env.pop("DOCKER_CONTEXT", None)

    def call(self, *args, stdin=None, extra=None):
        return docker(*args, env=dict(self.env, **(extra or {})), stdin=stdin)

    @contextmanager
    def locked(self):
        with self.file.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if self.file.is_symlink():
                raise Refused("service journal cannot be a symlink")
            self.state = json.loads(self.file.read_text()) if self.file.exists() else None
            if self.state is not None:
                if self.state["host"] != self.host:
                    raise Refused("service Docker endpoint changed; return to the original engine")
                if "id" in self.state and not re.fullmatch("[a-f0-9]{64}", self.state["id"]):
                    raise Refused("invalid container ID")
                if not re.fullmatch("[a-f0-9]{32}", self.state["token"]) or any(
                    not re.fullmatch("[a-f0-9]{16}", key) or not re.fullmatch("tw[a-f0-9]{24}", user)
                    for key, user in self.state["users"].items()
                ):
                    raise Refused("invalid service journal")
            yield

    @property
    def name(self):
        return f"twiggle-{self.kind}-{self.state['token']}"

    @property
    def owner(self):
        return hashlib.sha256(f"{self.reg.home}:{self.name}".encode()).hexdigest()

    def inspect(self):
        # Use the random name only for discovery. Execute and remove by full ID.
        rows = json.loads(self.call("container", "inspect", self.state.get("id", self.name)))
        row = rows[0]
        if (row["Name"] != "/" + self.name or row["Config"]["Labels"].get(LABEL) != self.owner
                or row["Image"] != self.state["image"] or not re.fullmatch("[a-f0-9]{64}", row["Id"])
                or self.state.get("id", row["Id"]) != row["Id"]):
            raise Refused("cannot prove service ownership; inspect the recorded container")
        return row

    def create(self, image):
        self.state = {"host": self.host, "token": secrets.token_hex(16), "image": image, "users": {}}
        write_json(self.file, self.state)
        if self.kind == "postgres":
            secret = "POSTGRES_PASSWORD"
            volume = "/var/lib/postgresql/data"
            args = []
        else:
            secret = "REDISCLI_AUTH"
            volume = "/data"
            # Provide the password through stdin, not the server argument list.
            args = ["sh", "-ec", ('printf "requirepass %s\\n" "$REDISCLI_AUTH" | '
                                  'docker-entrypoint.sh redis-server - --save "" --appendonly no --databases 2')]
        container = self.call(
            "run", "--pull=never", "-d", "--name", self.name, "--label", f"{LABEL}={self.owner}",
            "-p", f"{HOST}::{PORTS[self.kind]}", "--tmpfs", volume, "-e", secret, image, *args,
            extra={secret: secrets.token_hex(24)},
        )
        # A startup failure is never eligible for a batch hold. The pending
        # journal still identifies a partially created container by name and label.
        if not re.fullmatch("[a-f0-9]{64}", container):
            raise Refused("unexpected container ID")
        # PostgreSQL's temporary init server listens only on its Unix socket.
        probe = (["pg_isready", "-h", HOST, "-U", "postgres"] if self.kind == "postgres"
                 else ["redis-cli", "-e", "ping"])
        deadline = time.monotonic() + 35
        while True:
            try:
                response = self.call("exec", container, *probe)
                if self.kind == "postgres" or response == "PONG":
                    break
            except Refused:
                pass
            if time.monotonic() >= deadline:
                raise Refused(f"{self.kind} readiness timed out")
            time.sleep(0.1)
        self.state["id"] = container
        write_json(self.file, self.state)

    def exec(self, *args, stdin=None):
        return self.call("exec", "-i", self.state["id"], *args, stdin=stdin)

    def sql(self, statement):
        self.exec("psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-U", "postgres", stdin=statement)

    def provision(self, user, password):
        if self.kind == "postgres":
            self.sql(f"""
                REVOKE CONNECT ON DATABASE postgres, template1 FROM PUBLIC;
                CREATE ROLE {user} LOGIN PASSWORD '{password}';
                CREATE DATABASE {user} OWNER {user} ALLOW_CONNECTIONS false;
                REVOKE ALL ON DATABASE {user} FROM PUBLIC;
                ALTER DATABASE {user} ALLOW_CONNECTIONS true;
            """)
        else:
            # Keys and pub/sub channels have separate ACLs in Redis 7.
            self.exec("redis-cli", "-e", stdin=(
                f"ACL SETUSER {user} reset on >{password} ~{user}:* &{user}:* "
                "+ping +time +select +client|setname +client|setinfo +hello +@transaction "
                "+@list +@hash +@set +@sortedset +@string +@pubsub -pubsub "
                "+del +exists +expire +pexpire +ttl +pttl +type +unlink "
                "+evalsha +script|load +script|exists\n"
            ))

    def revoke(self, user):
        if self.kind == "postgres":
            self.sql(f"DROP DATABASE IF EXISTS {user} WITH (FORCE);\nDROP ROLE IF EXISTS {user};")
        else:
            # Revoke connections first. Only this generated prefix in the two
            # disposable broker/result DBs is eligible for deletion.
            script = ("local c='0' repeat local r=redis.call('SCAN',c,'MATCH',ARGV[1],'COUNT',100) "
                      "c=r[1] for _,k in ipairs(r[2]) do redis.call('UNLINK',k) end until c=='0' return 1")
            self.exec("redis-cli", "-e", stdin=f"ACL DELUSER {user}\n" + "".join(
                f'SELECT {db}\nEVAL "{script}" 0 {user}:*\n' for db in (0, 1)))

    def sweep(self, leaving=None, idle_limit=None):
        """Forget only stopped commands. A surviving child inherits the slot's run lock."""
        if not self.state:
            return
        users = self.state["users"]
        retired = [key for key in users if key == leaving or not self.reg.busy(key)]
        expired = (idle_limit is not None and not users
                   and time.time() - self.state.get("idle_since", 0) >= idle_limit)
        if len(retired) == len(users) and (expired or not held(self.reg) or "id" not in self.state):
            # A failed create may have left just the journal.
            selector = "id=" + self.state["id"] if "id" in self.state else f"name=^/{self.name}$"
            found = self.call("ps", "-aq", "--no-trunc", "--filter", selector)
            if found:
                self.call("rm", "-fv", self.inspect()["Id"])
            self.file.unlink()
            self.state = None
        elif retired:
            self.inspect()
            for key in retired:
                self.revoke(users[key])
                del users[key]
                if not users:
                    self.state["idle_since"] = time.time()
                write_json(self.file, self.state)

    @contextmanager
    def use(self, key, env):
        user = env["TWIGGLE_NAMESPACE"]
        password = secrets.token_hex(24)
        try:
            with self.locked():
                self.sweep(key)
                image = self.call("image", "inspect", "--format", "{{.Id}}", IMAGES[self.kind])
                if not self.state:
                    self.create(image)
                elif self.state["image"] != image:
                    raise Refused("service image changed; wait for the current pool to drain")
                row = self.inspect()
                if not row["State"]["Running"]:
                    raise Refused("shared service has stopped")
                ports = row["NetworkSettings"]["Ports"][f"{PORTS[self.kind]}/tcp"]
                if (not ports or len(ports) != 1 or ports[0]["HostIp"] != HOST
                        or not 0 < int(ports[0]["HostPort"]) < 65536):
                    raise Refused("expected one loopback service binding")
                self.state["users"][key] = user
                self.state.pop("idle_since", None)
                write_json(self.file, self.state)
                self.provision(user, password)
                self.state["launches"] = self.state.get("launches", 0) + 1
                write_json(self.file, self.state)
                credentials = f"{user}:{password}@{HOST}:{ports[0]['HostPort']}"
                if self.kind == "postgres":
                    env["TWIGGLE_POSTGRES_URL"] = f"postgresql://{credentials}/{user}"
                else:
                    env["TWIGGLE_REDIS_URL"] = "redis://" + credentials
            yield
        finally:
            with self.locked():
                self.sweep(key)


def collect(reg):
    files = [kind for kind in IMAGES if service_file(reg, kind).exists()]
    if files:
        host = endpoint()
        for kind in files:
            pool = Pool(reg, kind, host)
            with pool.locked():
                pool.sweep()
    return report(reg)


def expire_idle(reg, maximum):
    """Only a foreground hold owns this timer. Recheck demand under the service lock."""
    idle = {kind: row for kind, row in report(reg)["pools"].items() if not row["users"] and not row["pending"]}
    if not idle:
        return
    constrained = budget(reg.root)["scheduled_limit"] < LIVE_LIMIT
    # Check this outside the engine lock. New worktrees may be preparing
    # dependencies between waves; keep the existing engine briefly for them.
    incoming = incoming_batch(reg, maximum)
    for kind, row in idle.items():
        limit = idle_budget(maximum, row["launches"], constrained, incoming)
        if row.get("idle_s", maximum) < limit:
            continue
        pool = Pool(reg, kind, endpoint())
        with pool.locked():
            if pool.state:
                pool.sweep(idle_limit=idle_budget(maximum, pool.state.get("launches", 0), constrained, incoming))


def hold(reg, idle_seconds=None):
    """Retain only engines actually requested while a foreground batch is open."""
    reg.home.mkdir(mode=0o700, exist_ok=True)
    owner = reserve(reg.home / "services.hold")
    if not owner:
        raise Refused("a services hold is already active")

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    try:
        with owner:
            print(json.dumps({"held": True}), flush=True)
            if idle_seconds is None:
                sys.stdin.readline()
            else:
                while not select.select([sys.stdin], [], [], 1)[0]:
                    expire_idle(reg, idle_seconds)
    except KeyboardInterrupt:
        pass
    finally:
        collect(reg)
