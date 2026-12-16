#!/usr/bin/env python3
"""Targeted PostgreSQL and Redis integration test on private, temporary Unix sockets."""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import urlencode

from fullstack import ROOT, child_cpu
from queue_worker import redis, settings, sql
from usage import monitor

sys.path.insert(0, str(ROOT / "skills/twiggle/scripts"))
import routing
from discovery import Refused
from services import Pool

ROUTES = ["APP_PORT=port", "DATABASE_URL=postgres", "CACHE_URL=redis", "CACHE_PREFIX=prefix",
          "BROKER_URL=broker", "RESULT_BACKEND=results", "WORKER_QUEUE=queue"]
WORKER = Path(__file__).with_name("queue_worker.py").resolve()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


@contextmanager
def server(root, env, command, ready, config=None):
    """Own the direct child until reaped. No daemon, service manager or process discovery."""
    with subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, text=True) as proc:
        try:
            if config:
                proc.stdin.write(config)
            proc.stdin.close()
            deadline = time.monotonic() + 12
            while proc.poll() is None and time.monotonic() < deadline:
                if ready():
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("private fixture server not ready")
            yield
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise


class SocketPool(Pool):
    """Run the runtime's unmodified provision/revoke statements via local CLI transports."""

    def __init__(self, kind, root, env, password):
        self.kind, self.root = kind, root
        self.env = dict(env, **({"PGPASSWORD": password} if kind == "postgres" else {"REDISCLI_AUTH": password}))
        self.command = (["psql", "-h", str(root), "-d", "postgres", "-U", "postgres", "-w", "-At"]
                        if kind == "postgres" else ["redis-cli", "--raw", "-s", str(root / "redis.sock")])

    def query(self, *args, text=""):
        return subprocess.run([*self.command, *args], cwd=self.root, env=self.env, input=text, text=True,
                              capture_output=True, check=False, timeout=10)

    def exec(self, tool, *args, stdin=None):
        require(tool == self.command[0], "unexpected fixture client")
        result = self.query(*args, text=stdin or "")
        require(not result.returncode and "ERR " not in result.stdout and "ERROR:" not in result.stderr,
                f"{self.kind} administration failed")
        return result.stdout.strip()


@contextmanager
def engines(root, env):
    password = secrets.token_hex(24)
    password_file = root / "password"
    password_file.write_text(password + "\n")
    data = root / "pg"
    try:
        created = subprocess.run(["initdb", "-U", "postgres", "--no-locale", "-E", "UTF8", "-A", "scram-sha-256",
                                  "--pwfile", password_file, "--no-sync", "-D", data],
                                 cwd=root, env=env, capture_output=True, timeout=45, check=False)
        require(not created.returncode, "cannot initialize temporary PostgreSQL")
    finally:
        password_file.unlink()
    pg = SocketPool("postgres", root, env, password)
    cache = SocketPool("redis", root, env, secrets.token_hex(24))
    postgres = ["postgres", "-D", data, "-h", "", "-k", root, "-c", "unix_socket_permissions=0700",
                "-c", "shared_buffers=2MB", "-c", "max_connections=10", "-c", "autovacuum=off"]
    config = (f'port 0\nunixsocket "{root}/redis.sock"\nunixsocketperm 700\ndatabases 2\n'
              f'requirepass {cache.env["REDISCLI_AUTH"]}\nsave ""\nappendonly no\nmaxmemory 8mb\n')
    with server(root, env, postgres, lambda: pg.query("-Xq", "-c", "SELECT 1").returncode == 0), \
            server(root, env, ["redis-server", "-"], lambda: cache.query("PING").stdout.strip() == "PONG", config):
        yield pg, cache


def verify_revoked(pg, cache, name):
    require(not pg.exec("psql", "-Xq", stdin=f"SELECT 1 FROM pg_roles WHERE rolname='{name}';"
                                          f"SELECT 1 FROM pg_database WHERE datname='{name}';"), "database leaked")
    require(not cache.exec("redis-cli", "-e", stdin=f"ACL GETUSER {name}\n"), "Redis login leaked")
    for db in ("0", "1"):
        require(not cache.exec("redis-cli", "-n", db, "KEYS", name + ":*"), "Redis keys leaked")


@contextmanager
def launch(root, env, pg, cache, *, mismatch=False):
    name = "tw" + secrets.token_hex(12)
    dbpass, redispass = secrets.token_hex(24), secrets.token_hex(24)
    with ExitStack() as stack:
        # Run the postcondition even when a probe refuses after both logins exist.
        stack.callback(verify_revoked, pg, cache, name)
        for engine, secret in ((cache, redispass), (pg, dbpass)):
            stack.callback(engine.revoke, name)
            engine.provision(name, secret)
        assigned = dict(env, TWIGGLE_NAMESPACE=name, TWIGGLE_PORT_FILE="unused", TWIGGLE_CACHE_DIR="unused",
                        TWIGGLE_DB_PATH="unused", TWIGGLE_POSTGRES_URL=(
                            f"postgresql://{name}:{dbpass}@/{name}?" + urlencode({"host": str(root)})),
                        TWIGGLE_REDIS_URL=f"redis+unix://{name}:{redispass}@{root}/redis.sock")
        probe = WORKER
        if mismatch:
            probe = root / "bad-settings"
            probe.write_text('#!/bin/sh\nprintf \'{"WORKER_QUEUE":"shared"}\\n\'\n')
            probe.chmod(0o700)
        child = routing.checked_env(assigned, routing.profile(ROUTES), str(probe), root)
        cfg = settings(child)
        require(sql(cfg, "SELECT count(*) FROM pg_tables WHERE schemaname='public';") == "0", "dirty database")
        sql(cfg, "CREATE TABLE jobs (name text);")
        require(not redis(cfg, "GET", name + ":cache"), "dirty cache")
        require(not redis(cfg, "GET", name + ":result", role="RESULT_BACKEND"), "dirty results")
        yield cfg


def reject_cross_access(own, peer):
    prefix = peer["CACHE_PREFIX"]
    sql(own, "SELECT 1;", peer["WORKER_QUEUE"], "permission denied for database")
    for command in (("GET", prefix + "cache"), ("SET", prefix + "cache", "wrong"),
                    ("RPOP", prefix + peer["WORKER_QUEUE"]), ("LPUSH", prefix + peer["WORKER_QUEUE"], "wrong"),
                    ("PUBLISH", prefix + "channel", "wrong")):
        redis(own, *command, denial="NOPERM")
    redis(own, "GET", prefix + "result", role="RESULT_BACKEND", denial="NOPERM")
    redis(own, "SET", prefix + "result", "wrong", role="RESULT_BACKEND", denial="NOPERM")


def enqueue(cfg, job):
    prefix = cfg["CACHE_PREFIX"]
    redis(cfg, "SET", prefix + "cache", job)
    require(redis(cfg, "LPUSH", prefix + cfg["WORKER_QUEUE"], job) == "1", "unexpected queue depth")


def consume(root, env, cfg):
    result = subprocess.run([WORKER, "consume"], cwd=root, env={**env, **cfg},
                            capture_output=True, timeout=15, check=False)
    require(not result.returncode and not result.stdout and not result.stderr, "worker failed")


def verify(cfg, job, count):
    prefix = cfg["CACHE_PREFIX"]
    require(redis(cfg, "LLEN", prefix + cfg["WORKER_QUEUE"]) == "0", "job unclaimed")
    require(redis(cfg, "GET", prefix + "cache") == job, "wrong cached job")
    require(redis(cfg, "GET", prefix + "result", role="RESULT_BACKEND") == job, "wrong result")
    require(not redis(cfg, "GET", prefix + "result"), "result written to broker")
    require(sql(cfg, "SELECT count(*) FROM jobs;") == str(count)
            and sql(cfg, f"SELECT count(*) FROM jobs WHERE name='{job}';") == "1", "incorrect worker database")


def exercise(root, env, report):
    with engines(root, env) as (pg, cache), launch(root, env, pg, cache) as peer:
        report["postgres"] = pg.exec("psql", "-Xq", stdin="SHOW server_version;")
        info = cache.exec("redis-cli", "INFO", "server")
        report["redis"] = next(s.split(":")[1] for s in info.splitlines() if s.startswith("redis_version:"))
        with launch(root, env, pg, cache) as first:
            enqueue(first, "first")
            enqueue(peer, "peer")
            report["fixture_allocated_kib"] = sum(p.stat().st_blocks for p in root.rglob("*")) // 2
            reject_cross_access(first, peer)
            reject_cross_access(peer, first)
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(lambda cfg: consume(root, env, cfg), (first, peer)))
            verify(first, "first", 1)
            verify(peer, "peer", 1)
            enqueue(first, "again")  # Revoke a nonempty queue too.
        sql(first, "SELECT 1;", denial="password authentication failed")
        redis(first, "PING", denial="WRONGPASS")
        try:
            with launch(root, env, pg, cache, mismatch=True):
                raise RuntimeError("unverified application was admitted")
        except Refused as error:
            require("settings differ" in str(error), "unexpected settings failure")
        verify(peer, "peer", 1)
        with launch(root, env, pg, cache) as replacement:
            require(replacement["WORKER_QUEUE"] != first["WORKER_QUEUE"], "repeated namespace")
            enqueue(replacement, "replacement")
            consume(root, env, replacement)
            verify(replacement, "replacement", 1)
            enqueue(peer, "again")
            consume(root, env, peer)
            verify(peer, "again", 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", type=Path, help="directory containing initdb, postgres and psql")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    path = os.environ["PATH"]
    if args.pg_bin:
        path = str(args.pg_bin.resolve()) + os.pathsep + path
    for tool in ("initdb", "postgres", "psql", "redis-server", "redis-cli", "python3"):
        require(shutil.which(tool, path=path), f"missing {tool}")
    start, cpu = time.perf_counter(), child_cpu()
    report = {}
    with tempfile.TemporaryDirectory(prefix="twdb-") as folder, monitor(report):
        root = Path(folder).resolve()
        require(len(os.fsencode(root)) <= 87, "choose a shorter TMPDIR for private sockets")
        env = {"PATH": path, "HOME": str(root), "LC_ALL": "C", "TMPDIR": str(root)}
        exercise(root, env, report)
    report.update(elapsed_s=round(time.perf_counter() - start, 3), child_cpu_s=round(child_cpu() - cpu, 3),
                  namespaces=4, successful_jobs=4, denied_cross_checks=16, rejected_logins=2,
                  refused_probes=1, cleaned_namespaces=4)
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
