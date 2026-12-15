"""Clone-local application settings. Profiles contain names and roles, never values or commands."""

import json
import os
import re
import select
import stat
import subprocess
import time
from pathlib import Path

from discovery import Refused
from registry import write_json

# Positive list: no executable search paths, shell switches or general env templates.
SUFFIXES = {
    "host": ("HOST",), "port": ("PORT",), "port_file": ("PORT_FILE",),
    "cache": ("CACHE_DIR", "CACHE_PATH"), "sqlite": ("DB", "DB_PATH", "DATABASE_PATH"),
    "namespace": ("NAMESPACE",), "postgres": ("DATABASE_URL", "DB_URL", "POSTGRES_URL", "DSN"),
    "redis": ("REDIS_URL", "CACHE_URL"), "prefix": ("PREFIX",),
    "broker": ("BROKER_URL",), "results": ("RESULT_BACKEND", "RESULT_URL"),
    "queue": ("QUEUE", "QUEUE_NAME"),
}
JOBS = {"broker", "results", "queue"}
LIMIT = 16384


def profile_file(reg, name):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name):
        raise Refused("expected a short lowercase route profile name")
    return reg.home / f"routes-{name}.json"


def profile(entries):
    if not isinstance(entries, list) or not 1 <= len(entries) <= 32:
        raise Refused("supply 1 to 32 application settings as VARIABLE=role")
    mapping = {}
    for entry in entries:
        if not isinstance(entry, str):
            raise Refused("invalid application route")
        key, _, role = entry.partition("=")
        if (key in mapping or role not in SUFFIXES or not re.fullmatch("[A-Z][A-Z0-9_]{0,63}", key)
                or key.startswith(("TWIGGLE_", "PATCH_ENV_", "DOCKER_", "GIT_", "SSH_", "LD_", "DYLD_"))
                or not any(key == end or key.endswith("_" + end) for end in SUFFIXES[role])):
            raise Refused("invalid, duplicate or unsupported application route; use VARIABLE=role")
        mapping[key] = role
    roles = set(mapping.values())
    if "port" not in roles:
        raise Refused("route the application's listening port to port")
    if roles & JOBS and not JOBS <= roles:
        raise Refused("Redis jobs require broker, results and queue routes together")
    if roles & (JOBS | {"redis"}) and "prefix" not in roles:
        raise Refused("Redis routes require a key and channel prefix")
    return mapping


def load(reg, name):
    path = profile_file(reg, name)
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
                raise Refused("unsafe application route profile")
            return profile(json.loads(stream.read(LIMIT + 1)))
    except (OSError, ValueError, RecursionError) as error:
        raise Refused("missing or unreadable application route profile") from error


def manage(reg, args):
    path = profile_file(reg, args.name)
    if args.operation == "set":
        mapping = profile(args.settings)
        with reg.locked():
            if os.path.lexists(path):
                load(reg, args.name)  # Do not replace a link or an unrecognized file.
            write_json(path, args.settings)
    else:
        with reg.locked(read_only=args.operation == "show"):
            mapping = load(reg, args.name)
            if args.operation == "remove":
                path.unlink()
    return {"action": args.operation, "name": args.name, "routes": mapping}


def validate(reg, args, services):
    if args.level not in ("preview", "full") or args.services is None:
        raise Refused("--routes requires --level preview or full and an explicit --services list or none")
    mapping = load(reg, args.routes)
    roles = set(mapping.values())
    expected = roles & {"postgres", "redis"}
    if "queue" in roles:
        expected.update(("redis", "queue"))
    if expected != set(services):
        raise Refused("service declaration must match the profile's postgres, redis and queue routes exactly")
    return mapping


def verifier(path, root):
    check = Path(path)
    if not check.is_absolute():
        check = root / check
        if ".." in Path(path).parts or check.resolve() != check:
            raise Refused("relative route check must be inside the reserved checkout")
    if check.is_symlink() or not check.is_file() or not os.access(check, os.X_OK):
        raise Refused("route check must be a trusted executable file")
    return str(check)


def identity(check):
    info = os.stat(check, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise Refused("expected a regular route check")
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def application(env, mapping):
    """Construct the app and verifier environment only after the engine logins exist."""
    allowed = {"PATH", "HOME", "USER", "LOGNAME", "PWD", "LANG", "LC_ALL", "TERM", "TMPDIR",
               "TWIGGLE_SLOT", "PATCH_ENV_SLOT", "TWIGGLE_NAMESPACE", "TWIGGLE_PORT_FILE",
               "TWIGGLE_CACHE_DIR", "TWIGGLE_DB_PATH", "TWIGGLE_POSTGRES_URL", "TWIGGLE_REDIS_URL"}
    child = {key: env[key] for key in allowed if key in env}
    child["PORT"] = "0"
    namespace = env["TWIGGLE_NAMESPACE"]
    values = {"host": "127.0.0.1", "port": "0", "port_file": env["TWIGGLE_PORT_FILE"],
              "sqlite": env["TWIGGLE_DB_PATH"], "cache": env["TWIGGLE_CACHE_DIR"],
              "namespace": namespace, "prefix": namespace + ":", "queue": namespace}
    if env.get("TWIGGLE_POSTGRES_URL"):
        values["postgres"] = env["TWIGGLE_POSTGRES_URL"]
    if env.get("TWIGGLE_REDIS_URL"):
        url = env["TWIGGLE_REDIS_URL"]
        values.update(redis=url, broker=url + "/0", results=url + "/1")
    if not set(mapping.values()) <= values.keys():
        raise Refused("missing assigned service route")
    child.update({key: values[role] for key, role in mapping.items()})
    return child


def unique_settings(pairs):
    settings = dict(pairs)
    if len(settings) != len(pairs):
        raise Refused("duplicate application settings")
    return settings


def checked_env(env, mapping, check, root):
    """Compare effective settings over a bounded private pipe. Never log the response."""
    child = application(env, mapping)
    expected = {key: child[key] for key in mapping}
    deadline = time.monotonic() + 10
    data = bytearray()
    try:
        with subprocess.Popen([check], cwd=root, env=child, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                while len(data) <= LIMIT:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([proc.stdout], [], [], remaining)[0]:
                        raise Refused("application route check timed out")
                    chunk = os.read(proc.stdout.fileno(), 4096)
                    if not chunk:
                        break
                    data.extend(chunk)
                if len(data) > LIMIT or proc.wait(timeout=max(0, deadline - time.monotonic())):
                    raise Refused("application route check failed")
            finally:
                if proc.poll() is None:
                    proc.kill()
        if json.loads(data, object_pairs_hook=unique_settings) != expected:
            raise Refused("effective application settings differ from assigned routes; launch refused")
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired) as error:
        raise Refused("application route check failed") from error
    return child
