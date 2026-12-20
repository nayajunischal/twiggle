"""Local host adapters. A host owns a lease, not the lifetime of its terminal."""

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from components import needs
from discovery import Refused
from registry import reserve

HOSTS = {"claude": "claude", "codex": "codex", "codex-app": "codex", "opencode": "opencode"}


def executable(host, args):
    if args.release_on_success and not args.once:
        raise Refused("--release-on-success requires --once")
    if host == "codex-app":
        if args.prompt is not None:
            raise Refused("codex app opens a directory; enter the prompt in the app")
        if args.hooks or args.once or args.conversation:
            raise Refused("desktop windows do not support terminal hooks, conversation resume or --once")
    if args.once and not (args.prompt or "").strip():
        raise Refused("--once requires a nonempty --prompt")
    binary = shutil.which(HOSTS[host])
    if not binary:
        raise Refused(f"{HOSTS[host]} is not on PATH; run twiggle doctor")
    return os.path.abspath(binary)


def command(host, binary, path, args, flags, session):
    message = ["--", args.prompt] if args.prompt else []
    if host == "codex-app":
        return [binary, "app", path]
    if host == "opencode":
        if session:
            flags.extend(["--session", session])
        if args.once:
            return [binary, "run", "--format", "json", "--archived", *flags, *message]
        return [binary, path, *flags, *(["--prompt", args.prompt] if args.prompt else [])]
    if host == "codex":
        mode = ["exec", "--json", "--sandbox", "read-only"] if args.once else []
        resume = ["resume", session] if session else []
        return [binary, *mode, "--cd", path, *flags, *resume, *message]
    mode = ["--print", "--output-format", "json"] if args.once else []
    resume = ["--resume", session] if session else []
    return [binary, *mode, *flags, *resume, *message]


def add_commands(commands):
    start = commands.add_parser("start", help="reserve a new task branch and open a local agent")
    start.add_argument("host", choices=HOSTS)
    start.add_argument("branch")
    start.add_argument("--base", help="local revision instead of fetching origin HEAD")
    start.add_argument("--fresh", action="store_true", help="require a new worktree")
    start.add_argument("--reserve-only", action="store_true", help="return JSON without opening the host")
    start.add_argument("--explain", action="store_true", help="include candidate rankings with --reserve-only")
    start.set_defaults(handoff=False, conversation=False)
    resume = commands.add_parser("resume", help="reopen a paused task in its original host")
    resume.add_argument("lease")
    resume.add_argument("--conversation", action="store_true",
                        help="resume the last verified host conversation and enable hooks")
    for parser in (start, resume):
        parser.add_argument("--prompt", help="initial message for a terminal host")
        parser.add_argument("--once", action="store_true", help="run one terminal prompt, forwarding host JSON")
        parser.add_argument("--release-on-success", action="store_true",
                            help="return a clean lease after a successful --once turn")
        parser.add_argument("--hooks", action="store_true", help="verify the worktree on native host events")
        setup = parser.add_mutually_exclusive_group()
        setup.add_argument("--npm", action="store_true", help="prepare portable npm dependencies first")
        if parser is start:
            setup.add_argument("--task", help="classify an allocation hint without sending it to the host")
            setup.add_argument("--cold", action="store_true", help="prefer a source-only worktree")
            setup.add_argument("--needs", type=needs, help="prefer components, e.g. node:apps/web,python:api")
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


def verified_session(native):
    if native and (native["events"] or native.get("thread_started")):
        return native.get("session")
    return None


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
    result = {"host": agent["host"], "state": state}
    if native := agent.get("native"):
        result["events"] = native["events"]
        result["conversation_verified"] = bool(verified_session(native))
        if native.get("thread_started"):
            result["thread_started"] = True
    return result


def pause(reg, token, *, restore=None):
    with reg.locked():
        key, slot = reg.find_lease(token)
        if not slot.get("agent"):
            raise Refused("this lease was not created by start")
        if reg.host_busy(key):
            raise Refused("the agent launcher is still active")
        slot["agent"]["state"] = "paused"
        if restore:
            slot["agent"]["native"] = restore
        slot["updated"] = int(time.time())
        reg.save()
        return {"action": "paused", "id": key, "path": slot["path"], "branch": slot["branch"]}


def run_host(argv, env, guard, args, observe_thread):
    options = {"cwd": env["PWD"], "env": env, "pass_fds": (guard.fileno(),),
               "stdin": subprocess.DEVNULL if args.once else None}
    if not observe_thread:
        return subprocess.run(argv, **options, check=False).returncode, None
    # Codex exec opens its JSONL stream with a native thread ID even when
    # command hooks have not been reviewed. Never search tool or model text.
    with subprocess.Popen(argv, **options, stdout=subprocess.PIPE) as proc:
        first = proc.stdout.readline()
        sys.stdout.buffer.write(first)
        sys.stdout.buffer.flush()
        for line in proc.stdout:
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()
        status = proc.wait()
    try:
        event = json.loads(first)
    except ValueError:
        return status, None
    if not isinstance(event, dict) or event.get("type") != "thread.started":
        return status, None
    thread = event.get("thread_id")
    if not isinstance(thread, str) or not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", thread):
        return status, None
    return status, thread


def launch(reg, token, args, release):
    import alignment
    import native

    with reg.locked():
        key, slot = reg.find_lease(token)
        agent = slot.get("agent")
        if not agent:
            raise Refused("resume requires a lease created by start")
        if agent["state"] != "paused":
            raise Refused("agent already attached; if closed, confirm with pause --closed")
        host = agent["host"]
        binary = executable(host, args)
        path = slot["path"]
        _, env = alignment.snapshot(reg)
        # Keep other hosts' credentials out of the requested agent. OpenCode
        # supports both OpenAI and Anthropic as backends.
        prefixes = {"claude": ("CLAUDE_", "ANTHROPIC_"), "codex": ("CODEX_", "OPENAI_"),
                    "opencode": ("OPENCODE_", "OPENAI_", "ANTHROPIC_")}[HOSTS[host]]
        env.update((k, v) for k, v in args.host_env.items() if k.upper().startswith(prefixes))
        env.update(PWD=path, TWIGGLE_SESSION=agent["ticket"],
                   TWIGGLE_CLI=str(Path(__file__).resolve().with_name("twiggle.py")))
        env.pop("TWIGGLE_ATTACHMENT", None)
        if host == "opencode":
            env.pop("OPENCODE_SESSION_ID", None)
        flags = []
        previous = agent.pop("native", None)
        session = verified_session(previous) if args.conversation else None
        if args.conversation and not session:
            raise Refused("no verified conversation for this lease; resume the workspace with --hooks first")
        if args.hooks or args.conversation:
            flags = native.configure(host, env)
            env["TWIGGLE_ATTACHMENT"] = secrets.token_hex(16)
            agent["native"] = {"nonce": env["TWIGGLE_ATTACHMENT"], "session": session, "events": {}}
        elif args.once and host == "opencode":
            flags = ["--standalone"]
        argv = command(host, binary, path, args, flags, session)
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
            if args.npm:
                from npm_deps import prepare

                prepare(reg, token)
            with reg.locked(read_only=True):
                reg.find_lease(token)
            track_thread = host == "codex" and args.once and "native" in agent
            status, thread = run_host(argv, env, guard, args, track_thread)
        except (Refused, OSError, ValueError):
            guard.close()
            pause(reg, token, restore=previous)
            raise
        except KeyboardInterrupt:
            print("twiggle: host interrupted; lease retained. Check status before resuming.", file=sys.stderr)
            return 130
        if status < 0:
            # A signal is not a clean exit. Require closure confirmation after the lock drops.
            return 128 - status
        with reg.locked():
            _, current = reg.find_lease(token)
            # The App window and background services can outlive their launchers.
            current["agent"]["state"] = "external" if host == "codex-app" else "paused"
            observed = current["agent"].get("native")
            if thread and not status:
                if observed["session"] not in (None, thread):
                    raise Refused("Codex reported a different thread; confirm closure before resuming")
                observed.update(session=thread, thread_started=True)
            if observed and not observed["events"]:
                hint = " Review the definitions with /hooks in Codex." if host == "codex" else ""
                binding = "thread ID verified" if observed.get("thread_started") else "conversation unverified"
                print(f"twiggle: no hook callbacks received; {binding}." + hint, file=sys.stderr)
            current["updated"] = int(time.time())
            reg.save()
    if not status and args.release_on_success:
        release(reg, token)
    return status


def start(reg, args, acquire, release):
    if args.explain and not args.reserve_only:
        raise Refused("--explain requires --reserve-only")
    if args.reserve_only and (args.prompt is not None or args.hooks or args.once or args.release_on_success):
        raise Refused("supply host options when resuming, not with --reserve-only")
    if not args.reserve_only:
        executable(args.host, args)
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
    return launch(reg, token, args, release)
