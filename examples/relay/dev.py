"""One disposable local Relay environment. Own only this launch's processes and project."""

import argparse
import json
import os
import secrets
import select
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.request import urlopen

from store import migrate

HOST = "127.0.0.1"


@contextmanager
def services(full):
    project = "relay-" + secrets.token_hex(10)
    password = secrets.token_hex(18)
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
    env["RELAY_PASSWORD"] = password

    def compose(*args):
        result = subprocess.run(
            ["docker", "compose", "--progress", "quiet", "--env-file", os.devnull,
             "-f", "compose.yaml", "-p", project, *args],
            env=env, stdout=subprocess.PIPE, text=True, timeout=100, check=True,
        )
        return result.stdout.strip()

    def port(service, number):
        host, value = compose("port", service, str(number)).rsplit(":", 1)
        if host != HOST or not 0 < int(value) <= 65535:
            raise RuntimeError("Expected a local, dynamically published Docker port")
        return value

    print(f"Relay Compose project: {project}", file=sys.stderr)
    try:
        compose("up", "-d", "--wait", "--wait-timeout", "45", "db", *(["cache"] if full else []))
        db = port("db", 5432)
        os.environ["RELAY_DB"] = f"postgresql://relay:{password}@{HOST}:{db}/relay"
        os.environ["RELAY_NAMESPACE"] = os.getenv("TWIGGLE_NAMESPACE") or project
        os.environ.pop("RELAY_REDIS", None)
        if full:
            os.environ["RELAY_REDIS"] = f"redis://{HOST}:{port('cache', 6379)}"
        yield project
    finally:
        compose("down", "--volumes", "--timeout", "3")


@contextmanager
def child(*cmd, **options):
    process = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=sys.stderr, **options)
    try:
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def wait_for(probe, processes):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if any(p.poll() is not None for p in processes):
            raise RuntimeError("Relay subprocess stopped unexpectedly")
        if result := probe():
            return result
        time.sleep(0.05)
    raise RuntimeError("Relay readiness timed out")


def serve(mode, until_eof):
    full = mode == "full"
    with services(full) as project, ExitStack() as stack:
        info = {"project": project, "schema": migrate()}
        processes = []
        if mode != "migrate":
            with socket.socket() as sock:
                sock.bind((HOST, 0))
                port = sock.getsockname()[1]
                processes.append(stack.enter_context(child(
                    sys.executable, "-m", "uvicorn", "api:app", "--log-level", "warning",
                    "--fd", str(sock.fileno()), pass_fds=(sock.fileno(),),
                )))
            if full:
                processes.append(stack.enter_context(child(
                    sys.executable, "-m", "celery", "-A", "jobs", "--quiet", "worker",
                    "--pool=solo", "--concurrency=1", "--without-gossip", "--without-mingle",
                    "--without-heartbeat", "--hostname", f"{project}@localhost",
                )))
                ready = Path(stack.enter_context(TemporaryDirectory())) / "port"
                processes.append(stack.enter_context(child("node", "web.mjs", f"http://{HOST}:{port}", ready)))
                port = int(wait_for(lambda: ready.is_file() and ready.read_text(), processes))

            info["url"] = f"http://{HOST}:{port}"

            def ready_api():
                try:
                    with urlopen(info["url"] + "/api/tickets", timeout=2) as response:
                        return isinstance(json.load(response), list)
                except (URLError, TimeoutError):
                    return False

            wait_for(ready_api, processes)
            if full:
                from jobs import handoff

                handoff.delay().get(timeout=15)
            if file := os.getenv("TWIGGLE_PORT_FILE"):
                Path(file).write_text(str(port))

        print(json.dumps(info), flush=True)
        if mode == "migrate" and not until_eof:
            return
        while all(p.poll() is None for p in processes):
            if until_eof:
                if select.select([sys.stdin], [], [], 0.25)[0] and not sys.stdin.read(1):
                    return
            else:
                time.sleep(0.25)
        raise RuntimeError("Relay subprocess exited before shutdown")


def interrupt(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("migrate", "api", "full"), nargs="?", default="full")
    parser.add_argument("--until-eof", action="store_true", help="hold services until stdin closes")
    args = parser.parse_args()
    os.chdir(Path(__file__).resolve().parent)
    for key in list(os.environ):
        if key.startswith(("CELERY_", "PG", "RELAY_", "VITE_")):
            del os.environ[key]
    signal.signal(signal.SIGTERM, interrupt)
    try:
        serve(args.mode, args.until_eof)
    except KeyboardInterrupt:
        pass
