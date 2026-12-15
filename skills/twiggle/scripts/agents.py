"""Local host adapters. A host owns a lease, not the lifetime of its terminal."""

import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from discovery import Refused
from registry import reserve

HOSTS = {"claude": "claude", "codex": "codex", "codex-app": "codex", "opencode": "opencode"}


def executable(host, prompt):
    if host == "codex-app" and prompt is not None:
        raise Refused("codex app opens a directory; enter the prompt in the app")
    binary = shutil.which(HOSTS[host])
    if not binary:
        raise Refused(f"{HOSTS[host]} is not on PATH; run twiggle doctor")
    return os.path.abspath(binary)


def command(host, binary, path, prompt):
    if host == "codex-app":
        return [binary, "app", path]
    if host == "opencode":
        return [binary, path, *(["--prompt", prompt] if prompt else [])]
    options = ["--cd", path] if host == "codex" else []
    return [binary, *options, *(["--", prompt] if prompt else [])]


def add_commands(commands):
    start = commands.add_parser("start", help="reserve a new task branch and open a local agent")
    start.add_argument("host", choices=HOSTS)
    start.add_argument("branch")
    start.add_argument("--base", help="local revision instead of fetching origin HEAD")
    start.add_argument("--fresh", action="store_true", help="require a new worktree")
    start.add_argument("--reserve-only", action="store_true", help="return JSON without opening the host")
    start.set_defaults(handoff=False)
    resume = commands.add_parser("resume", help="reopen a paused task in its original host")
    resume.add_argument("lease")
    for parser in (start, resume):
        parser.add_argument("--prompt", help="initial message for a terminal host")
        setup = parser.add_mutually_exclusive_group()
        setup.add_argument("--npm", action="store_true", help="prepare portable npm dependencies first")
        if parser is start:
            setup.add_argument("--cold", action="store_true", help="prefer a source-only worktree")
    pause = commands.add_parser("pause", help="confirm an external or interrupted host has stopped")
    pause.add_argument("lease")
    pause.add_argument("--closed", action="store_true", required=True,
                       help="confirm no host, desktop window or background writer still uses this task")


def ticket_path(reg, name):
    # Only read private receipts in this registry. Never interpret arbitrary @file paths.
    if not re.fullmatch(r"@[0-9a-f]{16}", name):
        raise Refused("invalid session handle")
    return reg.home / f"{name[1:]}.ticket"


def resolve_ticket(reg, name):
    if not name.startswith("@"):
        return name
    path = ticket_path(reg, name)
    if not path.is_file() or path.is_symlink() or path.stat().st_mode & 0o077:
        raise Refused("missing, unsafe or expired session ticket")
    token = path.read_text().strip()
    with reg.locked(read_only=True):
        _, slot = reg.lookup(token)
        if slot.get("agent", {}).get("ticket") != name:
            raise Refused("ticket does not belong to this reservation")
    return token


def public_state(reg, key, slot):
    agent = slot.get("agent")
    if not agent:
        return None
    state = agent["state"]
    held = reg.host_busy(key)
    if state == "attached" and not held:
        state = "interrupted"
    elif state == "paused" and held:
        state = "attached"
    return {"host": agent["host"], "state": state}


def pause(reg, token):
    with reg.locked():
        key, slot = reg.find_lease(token)
        if not slot.get("agent"):
            raise Refused("this lease was not created by start")
        if reg.host_busy(key):
            raise Refused("the agent launcher is still active")
        slot["agent"]["state"] = "paused"
        slot["updated"] = int(time.time())
        reg.save()
        return {"action": "paused", "id": key, "path": slot["path"], "branch": slot["branch"]}


def launch(reg, token, prompt, npm):
    with reg.locked():
        key, slot = reg.find_lease(token)
        agent = slot.get("agent")
        if not agent:
            raise Refused("resume requires a lease created by start")
        if agent["state"] != "paused":
            raise Refused("agent already attached; if closed, confirm with pause --closed")
        host = agent["host"]
        binary = executable(host, prompt)
        path = slot["path"]
        guard = reserve(reg.host_lock(key))
        if not guard:
            raise Refused("the agent launcher is still active")
        agent["state"] = "attached"
        slot["updated"] = int(time.time())
        reg.save()

    # A separate host lock lets the agent run deps/tests/live commands in its lease.
    # If supervision is interrupted, leave 'attached' for explicit recovery.
    with guard:
        try:
            if npm:
                from npm_deps import prepare

                prepare(reg, token)
            with reg.locked(read_only=True):
                reg.find_lease(token)
            env = dict(os.environ, PWD=path, TWIGGLE_SESSION=agent["ticket"],
                       TWIGGLE_CLI=str(Path(__file__).resolve().with_name("twiggle.py")))
            result = subprocess.run(command(host, binary, path, prompt), cwd=path, env=env,
                                    pass_fds=(guard.fileno(),), check=False)
        except (Refused, OSError, ValueError):
            guard.close()
            pause(reg, token)
            raise
        except KeyboardInterrupt:
            print("twiggle: host interrupted; lease retained. Check status before resuming.", file=sys.stderr)
            return 130
        if result.returncode < 0:
            # A signal is not a clean exit. Require closure confirmation after the lock drops.
            return 128 - result.returncode
        with reg.locked():
            _, current = reg.find_lease(token)
            # The App window and background services can outlive their launchers.
            current["agent"]["state"] = "external" if host == "codex-app" else "paused"
            current["updated"] = int(time.time())
            reg.save()
    return result.returncode


def start(reg, args, acquire):
    if args.reserve_only and args.prompt is not None:
        raise Refused("supply --prompt when resuming, not with --reserve-only")
    if not args.reserve_only:
        executable(args.host, args.prompt)
    ticket = "@" + secrets.token_hex(8)
    args.owner = f"{args.host}:{secrets.token_hex(4)}"
    args.agent = {"host": args.host, "state": "paused", "ticket": ticket}
    info = acquire(reg, args)
    token = info.pop("lease")
    # A unique per-acquisition name never resolves to a later occupant of this slot.
    try:
        with os.fdopen(os.open(ticket_path(reg, ticket), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                       "w") as stream:
            stream.write(token + "\n")
    except OSError as error:
        raise Refused(f"could not save ticket; reservation {info['id']} retained in registry: {error}") from error
    receipt = f"Twiggle: {info['branch']} in {info['path']}  session {ticket}"
    if args.reserve_only:
        if args.npm:
            from npm_deps import prepare

            try:
                info["deps"] = prepare(reg, token)
            except (Refused, OSError, ValueError, KeyboardInterrupt):
                print(receipt, file=sys.stderr)
                raise
        return {**info, "host": args.host, "session": ticket}
    print(receipt, file=sys.stderr, flush=True)
    return launch(reg, token, args.prompt, args.npm)
