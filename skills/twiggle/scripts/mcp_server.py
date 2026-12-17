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

import fcntl
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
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


KINDS = {"string": str, "boolean": bool, "integer": int, "array": list}


def validate(schema, arguments):
    """Check arguments against the tool's input schema before anything runs."""
    if not isinstance(arguments, dict):
        raise ToolError("arguments must be an object")
    for name in schema.get("required", []):
        if name not in arguments:
            raise ToolError(f"missing argument '{name}'")
    for name, value in arguments.items():
        spec = schema["properties"].get(name)
        if spec is None:
            raise ToolError(f"unknown argument '{name}'")
        kind = spec["type"]
        if not isinstance(value, KINDS[kind]) or (kind == "integer" and isinstance(value, bool)):
            raise ToolError(f"{name} must be {'an' if kind[0] in 'aeiou' else 'a'} {kind}")
        if kind == "integer" and not spec["minimum"] <= value <= spec["maximum"]:
            raise ToolError(f"{name} must be from {spec['minimum']} to {spec['maximum']}")
        if kind == "array" and (len(value) < spec.get("minItems", 0)
                                or not all(isinstance(item, str) for item in value)):
            raise ToolError(f"{name} must be a nonempty list of strings")


def scrub(value):
    """Drop private handles from anything returned to the model."""
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if k not in PRIVATE}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


class Output:
    """A control command's output, kept whole up to CONTROL_LIMIT and marked if over."""

    def __init__(self, stream):
        self.chunks, self.size, self.overflow = [], 0, False
        self.thread = threading.Thread(target=self.drain, args=(stream,), daemon=True)
        self.thread.start()

    def drain(self, stream):
        for chunk in iter(lambda: stream.read1(65536), b""):
            if self.size + len(chunk) > CONTROL_LIMIT:
                self.overflow = True
                continue  # Keep reading so the writer never blocks.
            self.chunks.append(chunk)
            self.size += len(chunk)
        stream.close()

    def text(self):
        return os.fsdecode(b"".join(self.chunks))


def tail(fd):
    """The end of a task's output file, however much it printed."""
    size = os.fstat(fd).st_size
    data = os.pread(fd, OUTPUT_LIMIT * 4, max(0, size - OUTPUT_LIMIT * 4))
    text = os.fsdecode(data)
    return "…" + text[-OUTPUT_LIMIT:] if size > len(data) or len(text) > OUTPUT_LIMIT else text


def held(path):
    """True while any process still has the file open with its creator's lock."""
    try:
        with open(path, "rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False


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


def clone_key(common, *, create=False):
    """Private per-clone key, created once with owner-only access, by the first
    eligible acquisition. Same-user processes can read the registry anyway;
    the key only scopes receipts. None until it exists."""
    path = Path(common) / "twiggle-mcp.key"
    if not os.path.lexists(path):
        if not create:
            return None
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
        self._common = self._key = None

    # -- CLI plumbing -------------------------------------------------------

    def git(self, *args):
        result = subprocess.run(["git", "-C", self.directory, *args], capture_output=True, check=False)
        if result.returncode:
            raise ToolError(f"not a Git checkout: {self.directory}")
        return os.fsdecode(result.stdout).strip()

    def common(self):
        if self._common is None:
            self._common = self.git("rev-parse", "--path-format=absolute", "--git-common-dir")
        return self._common

    def key(self, *, create=False):
        if self._key is None:
            self._key = clone_key(self.common(), create=create)
        return self._key

    def env(self):
        """Child environment: this server's identity only, never the host chat's.
        Without a key yet, no receipt can exist, and none is needed to read."""
        hidden = {*SESSION_VARS.values(), *PRIVATE_VARS}
        env = {k: v for k, v in os.environ.items() if k not in hidden}
        if self.key():
            env["TWIGGLE_MCP_IDENTITY"] = self.key()
        return env

    def eligible(self):
        """Refuse acquisition where `work` would, before creating any metadata."""
        enabled = self.git("config", "--local", "--bool", "--default", "false", "--get", "twiggle.enabled")
        if enabled != "true":
            raise ToolError("chat workspaces are off for this clone; the user can run twiggle enable")
        if os.getenv("TWIGGLE_SESSION"):
            raise ToolError("already launched by Twiggle; check the existing session")
        if self.git("rev-parse", "--path-format=absolute", "--git-dir") != self.common():
            raise ToolError("use the existing task checkout; work starts only from the primary checkout")

    def spawn(self, args, timeout, *, extra=None):
        """Run a Twiggle control command. One that overruns is left to finish on
        its own: interrupting a reservation change could leave its state unknown."""
        proc = subprocess.Popen([sys.executable, "-EBS", str(CLI), "-C", self.directory, *args],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env={**self.env(), **(extra or {})}, start_new_session=True)
        out, err = Output(proc.stdout), Output(proc.stderr)
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            threading.Thread(target=proc.wait, daemon=True).start()
            raise ToolError(f"twiggle {args[0]} did not finish within {timeout} s and is still running. "
                            "Its result is not known yet: call twiggle_check before retrying.") from None
        for output in (out, err):
            output.thread.join(CONTROL_TIMEOUT)
        if out.overflow or err.overflow:
            raise ToolError(f"twiggle {args[0]} printed more than {CONTROL_LIMIT} bytes")
        return code, out.text(), err.text()

    def cli(self, *args, timeout=CONTROL_TIMEOUT, extra=None):
        code, stdout, stderr = self.spawn(args, timeout, extra=extra)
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
        self.eligible()
        lease = secrets.token_hex(16)
        receipt = handle(lease, b"TWIGGLE_MCP_IDENTITY:" + self.key(create=True).encode())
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
        """Output goes to files in the clone's holds folder for this slot, each
        locked by the open descriptor the command inherits. Any process still
        holding one, including a descendant that left the process group, keeps
        the slot busy: check reports it running, and release and reuse refuse,
        even after this server restarts. Nothing is signaled outside the group."""
        receipt = self.receipt(arguments)
        key = self.cli("check", receipt)["id"]
        if not re.fullmatch(r"[0-9a-f]{16}", key):
            raise ToolError("unexpected slot ID from twiggle")
        folder = Path(self.common()) / "twiggle" / "holds" / key
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = folder / f"run-{secrets.token_hex(8)}"
        files, writers, readers = [name.with_suffix(".out"), name.with_suffix(".err")], [], []
        try:
            for path in files:
                # Lock under a name the busy check ignores, then publish it: an
                # unlocked output file would read as finished.
                draft = path.with_name(path.name + "-new")
                writers.append(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
                fcntl.flock(writers[-1], fcntl.LOCK_EX)
                readers.append(os.open(draft, os.O_RDONLY | os.O_NOFOLLOW))
                os.rename(draft, path)
            flags = ["--prepare"] if arguments.get("prepare") else []
            proc = subprocess.Popen([sys.executable, "-EBS", str(CLI), "-C", self.directory, "run", *flags,
                                     receipt, "--", *arguments["command"]],
                                    stdin=subprocess.DEVNULL, stdout=writers[0], stderr=writers[1],
                                    env=self.env(), start_new_session=True)
        except BaseException:
            for path in files:
                path.unlink(missing_ok=True)
                path.with_name(path.name + "-new").unlink(missing_ok=True)
            for fd in readers:
                os.close(fd)
            raise
        finally:
            for fd in writers:
                os.close(fd)  # Only the command and its descendants hold the locks now.
        try:
            stopped = None
            try:
                code = proc.wait(timeout=arguments.get("timeout", RUN_TIMEOUT))
            except subprocess.TimeoutExpired:
                stopped = stop_group(proc, STOP_GRACE)
                code = None
            if stopped is False:
                marker = name.with_suffix(".pgid")
                marker.write_text(str(proc.pid))  # The group keeps the slot busy until it is gone.
            lingering = any(held(path) for path in files)
            result = {"exit_code": code, "timed_out": code is None,
                      "stdout": tail(readers[0]), "stderr": tail(readers[1])}
        finally:
            for fd in readers:
                os.close(fd)
        if not lingering and stopped is not False:
            for path in files:
                path.unlink(missing_ok=True)
        if stopped is False or lingering:
            result["output_incomplete"] = True
            result["warning"] = ("a process started by this command is still running, possibly outside its "
                                 "process group. The workspace stays busy and cannot be released or reused "
                                 "until it exits. Twiggle does not stop it; check twiggle_status.")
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
        tool = next((tool for tool in TOOLS if tool["name"] == name), None)
        if tool is None:
            raise ToolError(f"unknown tool {name}")
        validate(tool["inputSchema"], arguments)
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
        if ident is None:
            return  # A notification, or a request nobody could receive an answer to: never act on it.
        if isinstance(ident, bool) or not isinstance(ident, (str, int)):
            self.send({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request id"}})
            return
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
            if message.get("method") == "tools/call" and message.get("id") is not None:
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
