"""One watchdog per managed live launch. Only the parent signals its private group."""

import json
import os
import select
import signal
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

import services
from discovery import Refused
from outcome import complain
from registry import Registry, Sealed, reserve, write_json
from runtime import prepare_live


def supervise(reg, args, env, key, launch, number, permit, running):
    """Hand off the locked descriptors, keeping the sole write end of a private pipe."""
    read, write = os.pipe()
    request = {"root": str(reg.root), "key": key, "lease": args.lease, "sealed": isinstance(args.lease, Sealed),
               "command": args.command,
               "launch": launch, "services": args.services, "number": number, "timings": args.timings,
               "routes": args.routes, "mapping": args.mapping, "route_check": args.route_check,
               "route_identity": getattr(args, "route_identity", None),
               "permit": permit.fileno(), "running": running.fileno(), "grace": args.orphan_grace or 30}
    with os.fdopen(write, "wb") as controller:
        try:
            guard = subprocess.Popen(
                [sys.executable, "-EBS", str(Path(__file__).resolve()), str(read)], env=env,
                pass_fds=(read, request["permit"], request["running"]),
            )
        finally:
            os.close(read)
        controller.write(json.dumps(request).encode() + b"\n")
        controller.flush()
        try:
            return guard.wait()
        except KeyboardInterrupt:
            return 130  # The guardian also receives the foreground interrupt.


def terminate(app):
    # start_new_session makes the direct child a new session and group leader.
    # Its ID cannot be recycled until this single-threaded parent reaps it.
    # Signal the private group so wrappers (e.g. npm) don't strand their server.
    if app.poll() is None:
        try:
            os.killpg(app.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def watch(controller, request):
    if request["timings"]:
        from timings import enable

        enable("guardian")

    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, stop)

    def disconnected():
        return bool(select.select([controller], [], [], 0)[0])

    reg = Registry(request["root"])
    with ExitStack() as stack:
        permit = stack.enter_context(os.fdopen(request["permit"], "a"))
        with reg.locked(read_only=True):
            lease = Sealed(request["lease"]) if request.get("sealed") else request["lease"]
            key, slot = reg.find_lease(lease)
            if key != request["key"] or slot.get("borrowed"):
                raise Refused("live reservation changed")
            path = Path(slot["path"])
            if request["mapping"]:
                import routing

                if routing.load(reg, request["routes"]) != request["mapping"]:
                    raise Refused("application routes changed during admission")
        env = os.environ.copy()
        state = prepare_live(reg, stack, key, path, env, request["launch"], request["services"],
                             request["number"], permit)
        # Keep the guardian visible throughout service teardown, even after
        # the foreground leader has exited and its PID has become reusable.
        ownership = reserve(state / "guardian.lock")
        if not ownership:
            raise Refused("live guardian lock already held")
        stack.enter_context(ownership)
        if request["services"]:
            host = services.endpoint()
            for kind in reversed(request["services"]):
                if stopping or disconnected():
                    return 130
                stack.enter_context(services.Pool(reg, kind, host).use(key, env))
        if stopping or disconnected():
            return 130
        if request["mapping"]:
            if routing.identity(request["route_check"]) != request["route_identity"]:
                raise Refused("application route check changed during admission")
            env = routing.checked_env(env, request["mapping"], request["route_check"], path)
            if stopping or disconnected():
                return 130
        # The pipe is never inherited by the app. The app inherits both locks
        # so even loss of the guardian cannot make a live checkout reusable.
        with subprocess.Popen(request["command"], cwd=path, env=env,
                              start_new_session=True,
                              pass_fds=(request["running"], permit.fileno())) as app:
            info = {"guardian_pid": os.getpid(), "pid": app.pid, "grace_s": request["grace"]}
            if request["mapping"]:
                info["routing"] = "checked"
            deadline = None
            try:
                write_json(state / "process.json", dict(info, state="running"))
                while app.poll() is None:
                    if deadline is None and disconnected():
                        deadline = time.monotonic() + request["grace"]
                        write_json(state / "process.json", dict(info, state="orphaned"))
                    if stopping or (state / "stop").exists() or (deadline and time.monotonic() >= deadline):
                        write_json(state / "process.json", dict(info, state="stopping"))
                        terminate(app)
                        app.wait()
                        return 143  # A cancelled check cannot authorize automatic release.
                    time.sleep(0.1)
            except OSError:
                terminate(app)
                raise
            result = app.wait()
            if request["services"]:
                write_json(state / "process.json", dict(info, state="stopping"))
            if stopping or (state / "stop").exists():
                return 143
            return result if result >= 0 else 128 - result


if __name__ == "__main__":
    try:
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)  # Never auto-reap a process group leader.
        with os.fdopen(int(sys.argv[1]), "rb") as pipe:
            sys.exit(watch(pipe, json.loads(pipe.readline())))
    except (Refused, OSError, ValueError, KeyError) as error:
        complain(error)
        sys.exit(1)
