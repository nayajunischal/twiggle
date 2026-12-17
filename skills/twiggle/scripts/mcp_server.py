"""Model Context Protocol server: Twiggle workspaces as tools, over stdio.

One server serves one enabled clone, the project it starts in. Every call
runs the regular CLI through the same guarded path as a chat (`work`), so
locks, ownership checks and refusals all apply.

Reservations are bound to a private per-clone key, as a chat's are bound to
its session ID. `twiggle_acquire` returns a receipt: an HMAC of the private
lease under that key. The server keeps no state, so a restarted server
accepts the same receipt. A branch name never confers ownership, and a
receipt stops working once its reservation is released or the slot reused.
"""

import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

from integration import PRIVATE_VARS, SESSION_VARS, handle

CLI = Path(__file__).resolve().with_name("twiggle.py")
VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
PRIVATE = {"lease", "session", "ticket", "chat", "token"}
OUTPUT_LIMIT = 20000  # Characters kept from the end of a task command's output.
CONTROL_LIMIT = 16 << 20  # Bytes of Twiggle's own JSON; a reply is never cut short.
STOP_GRACE = 10  # Seconds a stopped task gets between SIGTERM and SIGKILL.
CONTROL_TIMEOUT = 300
RUN_TIMEOUT = 600
RECEIPT = {"type": "string", "description": "The receipt twiggle_acquire returned for this task. Keep it private."}
NEEDS = {"type": "string", "description": "Known dependency roots, e.g. node:apps/web,python:api"}

TOOLS = [
    {"name": "twiggle_acquire",
     "description": ("Reserve an isolated Git worktree on a new task branch for one independent coding task. "
                     "Edit, build and test only inside the returned path. Reuses prepared dependencies when "
                     "compatible. Starts from local HEAD; uncommitted files in the main checkout are not copied. "
                     "Call once per task. Keep the returned receipt for every later call on this task, "
                     "and keep it out of reports and commits."),
     "inputSchema": {"type": "object", "required": ["branch"], "additionalProperties": False, "properties": {
         "branch": {"type": "string", "description": "New unique task branch, e.g. task/fix-login"},
         "task": {"type": "string", "description": "Short non-sensitive hint used to pick a prepared workspace"},
         "needs": NEEDS,
         "cold": {"type": "boolean", "description": "Plain source edit; prefer a workspace without dependencies"},
         "base": {"type": "string", "description": "Starting revision (default HEAD)"}}}},
    {"name": "twiggle_check",
     "description": "Verify a reservation by its receipt: branch, path, setup and running state.",
     "inputSchema": {"type": "object", "required": ["receipt"], "additionalProperties": False,
                     "properties": {"receipt": RECEIPT}}},
    {"name": "twiggle_run",
     "description": ("Run one foreground command (argv list, no shell) inside a reserved workspace and return "
                     "its exit code and the end of its output. Set prepare after a successful dependency "
                     "install so later tasks can reuse it."),
     "inputSchema": {"type": "object", "required": ["receipt", "command"], "additionalProperties": False,
                     "properties": {
                         "receipt": RECEIPT,
                         "command": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                                     "description": "Program and arguments, e.g. [\"npm\", \"test\"]"},
                         "prepare": {"type": "boolean", "description": "Record successful dependency setup"},
                         "timeout": {"type": "integer", "minimum": 1, "maximum": 3600,
                                     "description": f"Seconds before the command is stopped (default {RUN_TIMEOUT})"}}}},
    {"name": "twiggle_release",
     "description": ("Return a finished workspace to the pool. The task branch and its commits are kept. "
                     "Refuses while there are uncommitted changes or running processes; never commit or "
                     "discard work just to release. Keep drafts reserved for review instead."),
     "inputSchema": {"type": "object", "required": ["receipt"], "additionalProperties": False,
                     "properties": {"receipt": RECEIPT}}},
    {"name": "twiggle_list",
     "description": ("List reservations made through MCP in this clone (no receipts), plus pool and live "
                     "capacity. Listing never grants access: use the receipt from twiggle_acquire."),
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}}},
    {"name": "twiggle_status",
     "description": "Read-only report of every worktree, live process, queue and resource signal in the clone.",
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}}},
    {"name": "twiggle_preflight",
     "description": ("Read-only estimate of workspace reuse, setup and preview blockers for a task, "
                     "without reserving or installing anything."),
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
         "task": {"type": "string", "description": "Short task description"},
         "needs": NEEDS,
         "live": {"type": "boolean", "description": "Also check preview capacity and service isolation"}}}},
]


class ToolError(Exception):
    pass


def scrub(value):
    """Drop private handles from anything returned to the model."""
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if k not in PRIVATE}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


class Output:
    """One output stream. A task's keeps only its end, however much it prints;
    a control command's is kept whole up to CONTROL_LIMIT, and marked if over."""

    def __init__(self, stream, *, tail):
        self.chunks, self.size, self.tail, self.overflow = deque(), 0, tail, False
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.drain, args=(stream,), daemon=True)
        self.thread.start()

    def drain(self, stream):
        for chunk in iter(lambda: stream.read1(65536), b""):
            with self.lock:
                if not self.tail and self.size + len(chunk) > CONTROL_LIMIT:
                    self.overflow = True
                    continue  # Keep reading so the writer never blocks.
                self.chunks.append(chunk)
                self.size += len(chunk)
                while (self.tail and len(self.chunks) > 1
                       and self.size - len(self.chunks[0]) >= OUTPUT_LIMIT * 4):
                    self.size -= len(self.chunks.popleft())
        stream.close()

    def text(self):
        with self.lock:
            data = os.fsdecode(b"".join(self.chunks))
        if self.tail and len(data) > OUTPUT_LIMIT:
            return "…" + data[-OUTPUT_LIMIT:]
        return data


def group_alive(proc):
    """True while any process of the command's own group remains, the leader included
    until it is reaped."""
    if proc.poll() is None:
        return True
    try:
        os.killpg(proc.pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop_group(proc, grace):
    """SIGTERM the whole group, then SIGKILL whatever is left after the grace period.
    Returns only once the group is gone (or after a bounded final wait)."""
    for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + wait
        while group_alive(proc) and time.monotonic() < deadline:
            time.sleep(0.05)
        if not group_alive(proc):
            return True
    return False


def clone_key(common):
    """Private per-clone key, created once with owner-only access. Same-user
    processes can read the registry anyway; the key only scopes receipts."""
    path = Path(common) / "twiggle-mcp.key"
    if not os.path.lexists(path):
        temp = path.with_name(f".twiggle-mcp-{secrets.token_hex(8)}")
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "w") as stream:
                stream.write(secrets.token_hex(32))
            try:
                os.link(temp, path)  # Atomic: concurrent servers agree on one key.
            except FileExistsError:
                pass
        finally:
            temp.unlink(missing_ok=True)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd) as stream:
        info = os.fstat(stream.fileno())
        if info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
            raise ToolError(f"unsafe MCP key file: {path}")
        key = stream.read().strip()
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ToolError(f"invalid MCP key file: {path}")
    return key


class Server:
    def __init__(self, directory):
        self.directory = os.path.abspath(directory)
        self.output = threading.Lock()
        self._env = None

    # -- CLI plumbing -------------------------------------------------------

    def env(self):
        """Child environment: this server's identity only, never the host chat's."""
        if self._env is None:
            result = subprocess.run(["git", "-C", self.directory, "rev-parse", "--path-format=absolute",
                                     "--git-common-dir"], capture_output=True, check=False)
            if result.returncode:
                raise ToolError(f"not a Git checkout: {self.directory}")
            hidden = {*SESSION_VARS.values(), *PRIVATE_VARS}
            env = {k: v for k, v in os.environ.items() if k not in hidden}
            env["TWIGGLE_MCP_IDENTITY"] = clone_key(os.fsdecode(result.stdout).strip())
            self._env = env
        return self._env

    def spawn(self, args, timeout, *, control, extra=None):
        """Run the CLI. A control command that overruns is left to finish on its
        own: interrupting a reservation change could leave its state unknown.
        A task command is stopped, its whole process group included, and the
        call returns within a bounded time even if something still holds its
        output open."""
        proc = subprocess.Popen([sys.executable, "-EBS", str(CLI), "-C", self.directory, *args],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env={**self.env(), **(extra or {})}, start_new_session=True)
        out, err = Output(proc.stdout, tail=not control), Output(proc.stderr, tail=not control)
        stopped = None
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            if control:
                threading.Thread(target=proc.wait, daemon=True).start()
                raise ToolError(f"twiggle {args[0]} did not finish within {timeout} s and is still running. "
                                "Its result is not known yet: call twiggle_check before retrying.") from None
            stopped = stop_group(proc, STOP_GRACE)
            code = None
        deadline = time.monotonic() + (5 if code is None else CONTROL_TIMEOUT if control else 5)
        for output in (out, err):
            # A descendant that left the process group can hold the pipe open forever.
            output.thread.join(max(0, deadline - time.monotonic()))
        if control and (out.overflow or err.overflow):
            raise ToolError(f"twiggle {args[0]} printed more than {CONTROL_LIMIT} bytes")
        incomplete = any(output.thread.is_alive() for output in (out, err))
        return code, out.text(), err.text(), {"stopped": stopped, "output_incomplete": incomplete}

    def cli(self, *args, timeout=CONTROL_TIMEOUT, extra=None):
        code, stdout, stderr, _ = self.spawn(args, timeout, control=True, extra=extra)
        if code:
            message = stderr.strip().removeprefix("twiggle: ") or f"twiggle exited {code}"
            if "expired or different chat handle" in message:
                message = ("this receipt does not name a current reservation: it was released, recovered "
                           "or replaced, or it came from another clone")
            raise ToolError(message)
        try:
            return json.loads(stdout)
        except ValueError as error:
            raise ToolError("unexpected output from twiggle") from error

    @staticmethod
    def receipt(arguments):
        receipt = arguments["receipt"]
        if not isinstance(receipt, str) or not re.fullmatch(r"@chat-[0-9a-f]{24}", receipt):
            raise ToolError("receipt must be the value twiggle_acquire returned")
        return receipt

    # -- tools --------------------------------------------------------------

    def twiggle_acquire(self, arguments):
        branch = arguments["branch"]
        if not isinstance(branch, str) or not branch or branch.startswith("-"):
            raise ToolError("branch must be a name that does not start with '-'")
        if sum(bool(arguments.get(k)) for k in ("task", "needs", "cold")) > 1:
            raise ToolError("choose at most one of task, needs and cold")
        args = ["work", "mcp", "--parallel", "--base", arguments.get("base") or "HEAD"]
        if arguments.get("task"):
            args.append(f"--task={arguments['task']}")
        if arguments.get("needs"):
            args.append(f"--needs={arguments['needs']}")
        if arguments.get("cold"):
            args.append("--cold")
        # Choose the private lease here, so the receipt is known even if the
        # reservation completes after this call gives up waiting for it.
        lease = secrets.token_hex(16)
        receipt = handle(lease, b"TWIGGLE_MCP_IDENTITY:" + self.env()["TWIGGLE_MCP_IDENTITY"].encode())
        try:
            result = self.cli(*args, "--", branch, extra={"TWIGGLE_MCP_LEASE": lease})
        except ToolError as error:
            if "still running" not in str(error):
                raise
            raise ToolError(f"{error} If it succeeds, its receipt is {receipt}: call twiggle_check with it "
                            "before acquiring again.") from None
        if result["lease"] != receipt:
            raise ToolError("unexpected receipt from twiggle")
        return {"receipt": result["lease"], "branch": result["branch"], "path": result["path"],
                "id": result["id"], "base": result["base"], "action": result["action"],
                "next": "Edit and test only under path. Pass the receipt to twiggle_check, twiggle_run "
                        "and twiggle_release. Keep it out of reports and commits."}

    def twiggle_check(self, arguments):
        return scrub(self.cli("check", self.receipt(arguments)))

    def twiggle_run(self, arguments):
        receipt = self.receipt(arguments)
        command = arguments["command"]
        if not isinstance(command, list) or not command or not all(isinstance(p, str) for p in command):
            raise ToolError("command must be a nonempty list of strings")
        timeout = arguments.get("timeout") or RUN_TIMEOUT
        if not isinstance(timeout, int) or not 1 <= timeout <= 3600:
            raise ToolError("timeout must be from 1 to 3600 seconds")
        flags = ["--prepare"] if arguments.get("prepare") else []
        code, stdout, stderr, info = self.spawn(["run", *flags, receipt, "--", *command], timeout, control=False)
        result = {"exit_code": code, "timed_out": code is None, "stdout": stdout, "stderr": stderr}
        if info["stopped"] is False:
            result["warning"] = "some processes of the command did not stop; check twiggle_status"
        if info["output_incomplete"]:
            result["output_incomplete"] = True
        return result

    def twiggle_release(self, arguments):
        try:
            return scrub(self.cli("release", self.receipt(arguments)))
        except ToolError as error:
            raise ToolError(f"{error}\nUnless the receipt is no longer current, the workspace is still "
                            "reserved.") from error

    def twiggle_list(self, arguments):
        report = self.cli("status", "--json")
        rows = [{k: row.get(k) for k in ("id", "branch", "path", "state")} for row in report["worktrees"]
                if row.get("kind") == "pool" and str(row.get("owner") or "").startswith("mcp:")]
        return {"reservations": rows, "pool": report["pool"], "pool_limit": report["pool_limit"],
                "available": report["available"], "live": report["live"], "live_limit": report["live_limit"]}

    def twiggle_status(self, arguments):
        return scrub(self.cli("status", "--json"))

    def twiggle_preflight(self, arguments):
        args = ["preflight", "--json"]
        if arguments.get("needs"):
            args.append(f"--needs={arguments['needs']}")
        if arguments.get("live"):
            args.append("--live")
        return scrub(self.cli(*args, "--", arguments.get("task") or ""))

    # -- JSON-RPC -----------------------------------------------------------

    def call(self, name, arguments):
        if name not in {tool["name"] for tool in TOOLS}:
            raise ToolError(f"unknown tool {name}")
        if not isinstance(arguments, dict):
            raise ToolError("arguments must be an object")
        try:
            result = getattr(self, name)(arguments)
        except KeyError as error:
            raise ToolError(f"missing argument {error}") from error
        except OSError as error:
            raise ToolError(str(error)) from error
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                "structuredContent": result, "isError": False}

    def handle(self, message):
        method, ident = message.get("method"), message.get("id")
        params = message.get("params") or {}
        if method == "initialize":
            requested = params.get("protocolVersion")
            return {"protocolVersion": requested if requested in VERSIONS else VERSIONS[0],
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "twiggle", "version": "1"},
                    "instructions": ("Use twiggle_acquire once per independent coding task, then edit and test "
                                     "only in the returned path. Keep its receipt for follow-ups. Release only "
                                     "when the work is committed or no longer needed, and the user agrees.")}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": TOOLS}
        if method == "tools/call":
            try:
                return self.call(params.get("name"), params.get("arguments") or {})
            except ToolError as error:
                return {"content": [{"type": "text", "text": str(error)}], "isError": True}
        if ident is None:
            return None  # Notifications need no reply.
        raise LookupError(method)

    def respond(self, message):
        ident = message.get("id")
        try:
            reply = {"jsonrpc": "2.0", "id": ident, "result": self.handle(message)}
        except LookupError as error:
            reply = {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"unknown method {error}"}}
        except Exception as error:  # noqa: BLE001 -- answer every request; one bug must not hang the client.
            reply = {"jsonrpc": "2.0", "id": ident, "error": {"code": -32603, "message": str(error)}}
        if ident is not None:
            self.send(reply)

    def send(self, payload):
        data = json.dumps(payload, separators=(",", ":")) + "\n"
        with self.output:
            sys.stdout.write(data)
            sys.stdout.flush()

    def serve(self, stream=None):
        workers = []
        for line in stream or sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                self.send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                continue
            if not isinstance(message, dict):
                self.send({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}})
                continue
            if message.get("method") == "tools/call":
                # Long commands must not block pings or other workspaces.
                worker = threading.Thread(target=self.respond, args=(message,), daemon=True)
                worker.start()
                workers.append(worker)
            else:
                self.respond(message)
        for worker in workers:
            worker.join()
        return 0


def serve(directory):
    return Server(directory).serve()
