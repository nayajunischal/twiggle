#!/usr/bin/env -S python3 -IBS
"""One-shot fixture worker. The settings probe and worker use the same loader."""

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def settings(env):
    # The fixture accepts private Unix sockets only, never the user's server defaults.
    pg = urlsplit(env["DATABASE_URL"])
    cache = urlsplit(env["CACHE_URL"])
    prefix = env["CACHE_PREFIX"]
    broker, backend = env["BROKER_URL"], env["RESULT_BACKEND"]
    queue = env["WORKER_QUEUE"]
    if (pg.scheme != "postgresql" or pg.hostname or cache.scheme != "redis+unix" or cache.hostname
            or not Path(cache.path).is_absolute() or not pg.password or not cache.password
            or parse_qs(pg.query) != {"host": [str(Path(cache.path).parent)]}
            or pg.username != queue or cache.username != queue or pg.path != "/" + queue
            or prefix != queue + ":" or broker != env["CACHE_URL"] + "/0"
            or backend != env["CACHE_URL"] + "/1"):
        raise ValueError("unexpected fixture settings")
    return {"APP_PORT": str(int(env["APP_PORT"])), "DATABASE_URL": pg.geturl(), "CACHE_URL": cache.geturl(),
            "CACHE_PREFIX": prefix, "BROKER_URL": broker, "RESULT_BACKEND": backend, "WORKER_QUEUE": queue}


def command(argv, env, text, *, denial=None):
    proc = subprocess.run(argv, env=env, input=text, text=True, capture_output=True, timeout=10, check=False)
    if denial:
        if denial not in proc.stderr + proc.stdout:
            raise RuntimeError("expected explicit access denial")
    elif proc.returncode or proc.stderr.strip():
        raise RuntimeError("fixture client failed")
    return proc.stdout.strip()


def sql(config, statement, database=None, denial=None):
    url = urlsplit(config["DATABASE_URL"])
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C", "PGHOST": parse_qs(url.query)["host"][0],
           "PGUSER": url.username, "PGPASSWORD": url.password, "PGDATABASE": database or url.path[1:],
           "PGCONNECT_TIMEOUT": "3"}
    return command(["psql", "-XqAtw", "-v", "ON_ERROR_STOP=1"], env, statement, denial=denial)


def redis(config, *args, role="BROKER_URL", denial=None):
    endpoint, db = config[role].rsplit("/", 1)
    url = urlsplit(endpoint)
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C", "REDISCLI_AUTH": url.password}
    return command(["redis-cli", "--raw", "-e", "-s", url.path, "--user", url.username, "-n", db, *args],
                   env, "", denial=denial)


def consume(config):
    prefix = config["CACHE_PREFIX"]
    job = redis(config, "RPOP", prefix + config["WORKER_QUEUE"])
    if job not in ("first", "peer", "again", "replacement"):
        raise RuntimeError("missing or unexpected job")
    sql(config, f"INSERT INTO jobs VALUES ('{job}');")
    redis(config, "SET", prefix + "result", job, role="RESULT_BACKEND")


if __name__ == "__main__":
    config = settings(os.environ)
    if sys.argv[1:] == ["consume"]:
        consume(config)
    elif not sys.argv[1:] and not sys.stdout.isatty():
        print(json.dumps(config))
    else:
        raise SystemExit("Use the isolation driver")
