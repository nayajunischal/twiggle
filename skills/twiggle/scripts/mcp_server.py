"""Model Context Protocol server: Twiggle workspaces as tools, over stdio.

Each tool call runs the regular CLI in a child process, so the same locks,
ownership checks and refusals apply. Private lease tokens stay inside this
server process: tools address a workspace by its task branch, and only
reservations made by this server can be checked, used or released through it.
"""

import json
import os
import secrets
import signal
import subprocess
import sys
import threading
from pathlib import Path

CLI = Path(__file__).resolve().with_name("twiggle.py")
VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
PRIVATE = {"lease", "session", "ticket", "chat", "token"}
OUTPUT_LIMIT = 20000
NEEDS = {"type": "string", "description": "Known dependency roots, e.g. node:apps/web,python:api"}
REPO = {"type": "string", "description": "Absolute path of the Git checkout. Defaults to the server's project."}
BRANCH = {"type": "string", "description": "The task branch returned by twiggle_acquire."}

TOOLS = [
    {"name": "twiggle_acquire",
     "description": ("Reserve an isolated Git worktree on a new task branch for one independent coding task. "
                     "Edit, build and test only inside the returned path. Reuses prepared dependencies when "
                     "compatible. Starts from local HEAD; uncommitted files in the main checkout are not copied. "
                     "Call once per task, then reuse the same branch for follow-ups."),
     "inputSchema": {"type": "object", "required": ["branch"], "additionalProperties": False, "properties": {
         "branch": {"type": "string", "description": "New unique task branch, e.g. task/fix-login"},
         "task": {"type": "string", "description": "Short non-sensitive hint used to pick a prepared workspace"},
         "needs": NEEDS,
         "cold": {"type": "boolean", "description": "Plain source edit; prefer a workspace without dependencies"},
         "base": {"type": "string", "description": "Starting revision (default HEAD)"},
         "repo": REPO}}},
    {"name": "twiggle_check",
     "description": "Verify a workspace reserved by this server: its branch, path, setup and running state.",
     "inputSchema": {"type": "object", "required": ["branch"], "additionalProperties": False,
                     "properties": {"branch": BRANCH, "repo": REPO}}},
    {"name": "twiggle_run",
     "description": ("Run one foreground command (argv list, no shell) inside a reserved workspace and return "
                     "its exit code and output. Set prepare after a successful dependency install so later "
                     "tasks can reuse it."),
     "inputSchema": {"type": "object", "required": ["branch", "command"], "additionalProperties": False,
                     "properties": {
                         "branch": BRANCH,
                         "command": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                                     "description": "Program and arguments, e.g. [\"npm\", \"test\"]"},
                         "prepare": {"type": "boolean", "description": "Record successful dependency setup"},
                         "timeout": {"type": "integer", "minimum": 1, "maximum": 3600,
                                     "description": "Seconds before the command is stopped (default 600)"},
                         "repo": REPO}}},
    {"name": "twiggle_release",
     "description": ("Return a finished workspace to the pool. The task branch and its commits are kept. "
                     "Refuses while there are uncommitted changes or running processes; never commit or "
                     "discard work just to release. Keep drafts reserved for review instead."),
     "inputSchema": {"type": "object", "required": ["branch"], "additionalProperties": False,
                     "properties": {"branch": BRANCH, "repo": REPO}}},
    {"name": "twiggle_list",
     "description": "List workspaces reserved by this server, plus pool capacity for the repository.",
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {"repo": REPO}}},
    {"name": "twiggle_status",
     "description": "Read-only report of every worktree, live process, queue and resource signal in the clone.",
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {"repo": REPO}}},
    {"name": "twiggle_preflight",
     "description": ("Read-only estimate of workspace reuse, setup and preview blockers for a task, "
                     "without reserving or installing anything."),
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
         "task": {"type": "string", "description": "Short task description"},
         "needs": NEEDS,
         "live": {"type": "boolean", "description": "Also check preview capacity and service isolation"},
         "repo": REPO}}},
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


def tail(text):
    return text if len(text) <= OUTPUT_LIMIT else "…" + text[-OUTPUT_LIMIT:]


class Server:
    def __init__(self, directory):
        self.directory = os.path.abspath(directory)
        self.owner = f"mcp:{secrets.token_hex(4)}"
        self.leases = {}  # (root, branch) -> private lease token
        self.lock = threading.Lock()
        self.output = threading.Lock()

    # -- CLI plumbing -------------------------------------------------------

    def cli(self, repo, *args, timeout=120, parse=True):
        env = {k: v for k, v in os.environ.items() if k != "TWIGGLE_SESSION"}
        proc = subprocess.Popen([sys.executable, "-EBS", str(CLI), "-C", repo, *args], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, start_new_session=True)
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                stdout, stderr = proc.communicate(timeout=10)
            except (subprocess.TimeoutExpired, ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
                stdout, stderr = proc.communicate()
            return None, os.fsdecode(stdout), os.fsdecode(stderr) + f"\nstopped after {timeout} s"
        stdout, stderr = os.fsdecode(stdout), os.fsdecode(stderr)
        if not parse:
            return proc.returncode, stdout, stderr
        if proc.returncode:
            message = stderr.strip().removeprefix("twiggle: ") or f"twiggle exited {proc.returncode}"
            raise ToolError(message)
        try:
            return json.loads(stdout)
        except ValueError as error:
            raise ToolError("unexpected output from twiggle") from error

    def root(self, arguments):
        repo = arguments.get("repo") or self.directory
        if not os.path.isabs(repo):
            raise ToolError("repo must be an absolute path")
        result = subprocess.run(["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, check=False)
        if result.returncode:
            raise ToolError("not a Git checkout: " + repo)
        # Key leases by the shared repository so any worktree of the clone finds them.
        return repo, os.fsdecode(result.stdout).strip()

    def lease(self, arguments):
        repo, common = self.root(arguments)
        branch = arguments["branch"]
        with self.lock:
            token = self.leases.get((common, branch))
        if not token:
            raise ToolError(f"no workspace for {branch!r} was reserved by this server; "
                            "use twiggle_list, or ask the user to run `twiggle recover BRANCH` in a terminal")
        return repo, common, branch, token

    # -- tools --------------------------------------------------------------

    def twiggle_acquire(self, arguments):
        repo, common = self.root(arguments)
        branch = arguments["branch"]
        if branch.startswith("-"):
            raise ToolError("branch names cannot start with '-'")
        args = ["acquire", "--owner", self.owner, "--base", arguments.get("base") or "HEAD"]
        if arguments.get("task"):
            args += ["--task", arguments["task"]]
        if arguments.get("needs"):
            args += [f"--needs={arguments['needs']}"]
        if arguments.get("cold"):
            args.append("--cold")
        if sum(bool(arguments.get(k)) for k in ("task", "needs", "cold")) > 1:
            raise ToolError("choose at most one of task, needs and cold")
        result = self.cli(repo, *args, "--", branch, timeout=900)
        with self.lock:
            self.leases[(common, result["branch"])] = result["lease"]
        return {"branch": result["branch"], "path": result["path"], "id": result["id"], "base": result["base"],
                "action": result["action"], "matching_components": result.get("matching_components", []),
                "preparation_matches": result.get("preparation_matches"),
                "next": "Edit and test only under path. Use twiggle_run for commands that need the reservation."}

    def twiggle_check(self, arguments):
        repo, _, _, token = self.lease(arguments)
        return scrub(self.cli(repo, "check", token))

    def twiggle_run(self, arguments):
        repo, _, _, token = self.lease(arguments)
        command = arguments["command"]
        if not command or not all(isinstance(part, str) for part in command):
            raise ToolError("command must be a nonempty list of strings")
        flags = ["--prepare"] if arguments.get("prepare") else []
        timeout = int(arguments.get("timeout") or 600)
        code, stdout, stderr = self.cli(repo, "run", *flags, token, "--", *command, timeout=timeout, parse=False)
        return {"exit_code": code, "stdout": tail(stdout), "stderr": tail(stderr)}

    def twiggle_release(self, arguments):
        repo, common, branch, token = self.lease(arguments)
        try:
            result = self.cli(repo, "release", token)
        except ToolError as error:
            raise ToolError(f"{error}\nThe workspace is still reserved.") from error
        with self.lock:
            self.leases.pop((common, branch), None)
        return scrub(result)

    def twiggle_list(self, arguments):
        repo, common = self.root(arguments)
        report = self.cli(repo, "status", "--json")
        with self.lock:
            mine = {branch for (root, branch) in self.leases if root == common}
        rows = [{k: row.get(k) for k in ("id", "branch", "path", "state")}
                for row in report["worktrees"] if row.get("kind") == "pool" and row.get("branch") in mine]
        return {"workspaces": rows, "pool": report["pool"], "pool_limit": report["pool_limit"],
                "available": report["available"], "live": report["live"], "live_limit": report["live_limit"]}

    def twiggle_status(self, arguments):
        repo, _ = self.root(arguments)
        return scrub(self.cli(repo, "status", "--json"))

    def twiggle_preflight(self, arguments):
        repo, _ = self.root(arguments)
        args = ["preflight", "--json"]
        if arguments.get("needs"):
            args += [f"--needs={arguments['needs']}"]
        if arguments.get("live"):
            args.append("--live")
        return scrub(self.cli(repo, *args, "--", arguments.get("task") or ""))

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
                                     "only in the returned path. Reuse the branch for follow-ups. Release only "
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
            result = self.handle(message)
            reply = {"jsonrpc": "2.0", "id": ident, "result": result}
        except LookupError as error:
            reply = {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"unknown method {error}"}}
        except Exception as error:  # Keep serving: one failed call must not end the session.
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
            if message.get("method") in ("tools/call",):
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
