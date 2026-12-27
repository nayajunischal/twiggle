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
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import private_state
from drain import FINAL_BUDGET
from integration import PRIVATE_VARS, handle, host_secret, session_value
from outcome import Cleanup, complaint, quietly
from registry import HoldFile, seal

CLI = Path(__file__).resolve().with_name("twiggle.py")
DRAIN = CLI.with_name("drain.py")
RELAY_WAIT = FINAL_BUDGET + 3  # Seconds to wait for the relay after the command ends.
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
                     "compatible. Starts from the default branch; other local commits and uncommitted files are not included. "
                     "Call once per task. Keep the returned receipt for every later call on this task, "
                     "and keep it out of reports and commits."),
     "inputSchema": {"type": "object", "required": ["branch"], "additionalProperties": False, "properties": {
         "branch": {"type": "string", "description": "New unique task branch, e.g. task/fix-login"},
         "task": {"type": "string", "description": "Short non-sensitive hint used to pick a prepared workspace"},
         "needs": NEEDS,
         "cold": {"type": "boolean", "description": "Plain source edit; prefer a workspace without dependencies"},
         "base": {"type": "string", "description": "Starting revision, e.g. HEAD to build on the current branch (default: the default branch)"}}}},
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


def valid(value):
    """The same value with nothing a strict JSON reader refuses. Python keeps an
    undecodable byte of a path or message as half a surrogate pair, and a client
    that drops such a reply waits for it forever."""
    if isinstance(value, str):
        return re.sub("[\ud800-\udfff]", "\ufffd", value)
    if isinstance(value, dict):
        return {valid(k): valid(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [valid(v) for v in value]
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


def tail(path, confirmed=False):
    """The end of a task's output, as the relay last published it. A stream the
    relay confirmed saving must be there and well formed: otherwise raise
    OSError or ValueError rather than show it as empty."""
    from discovery import Refused

    try:
        data = path.read_bytes()  # A HoldFile: by name in the checked folder.
    except FileNotFoundError:
        if confirmed:
            raise
        return ""
    except Refused as error:  # A link or special file swapped in: never read through it.
        raise ValueError(f"unsafe output record: {path.name}") from error
    total, newline, kept = data.partition(b"\n")
    total = total.strip()  # Right-aligned by the relay.
    if not (newline and total.isdigit()):
        if confirmed or data:
            raise ValueError(f"damaged output record: {Path(path).name}")
        return ""
    text = kept.decode("utf-8", "replace")  # A program may print anything.
    cut = int(total) > len(kept) or len(text) > OUTPUT_LIMIT
    return "…" + text[-OUTPUT_LIMIT:] if cut else text


DONE_RECORD = re.compile(rb"(stdout|stderr) (saved|lost)")


def read_done(path):
    """The relay's record of which streams it saved: ({stream: "saved"|"lost"}, None),
    (None, None) while it has not finished, or (None, error) when it exists but
    cannot be read or is not exactly one record per stream: completion then
    stays unconfirmed, and the known exit code is still returned."""
    from discovery import Refused

    try:
        data = path.read_bytes(4096)  # A HoldFile: by name in the checked folder.
    except FileNotFoundError:
        return None, None
    except (OSError, Refused) as error:
        return None, error
    records = {}
    for line in data.removesuffix(b"\n").split(b"\n"):
        match = DONE_RECORD.fullmatch(line)
        if not match or match[1].decode() in records:
            return None, ValueError("the record is damaged")
        records[match[1].decode()] = match[2].decode()
    if set(records) != {"stdout", "stderr"}:
        return None, ValueError("the record is incomplete")
    return records, None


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


def key_folder():
    """Where MCP keys live: outside every project and its .git, so an agent
    reading files in its checkout or the shared Git folder never sees one."""
    return private_state.state_home() / "mcp-keys"


def private_folder(folder):
    """Create the key folders owner-only; a link or shared folder is refused."""
    try:
        private_state.private_folder(folder)
    except private_state.UnsafeFolder as error:
        raise ToolError(f"unsafe MCP key folder: {error}") from error


def read_key(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
                or info.st_nlink != 1):
            raise ToolError(f"unsafe MCP key file: {path}")
        key = stream.read(128).strip()
    # Checked as bytes, so no content can raise anything but ToolError.
    if not re.fullmatch(rb"[0-9a-f]{64}", key):
        raise ToolError(f"invalid MCP key file: {path}")
    return key.decode("ascii")


def write_key(path, key):
    """Atomic and exclusive: concurrent servers agree on one key."""
    temp = path.with_name(f".twiggle-mcp-{secrets.token_hex(8)}")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(key)
        try:
            os.link(temp, path)
        except FileExistsError:
            pass
    finally:
        temp.unlink(missing_ok=True)


def clone_key(common, *, create=False):
    """Private per-clone key, created once with owner-only access by the first
    eligible acquisition, or carried over once from the older location in
    the shared Git folder. The key scopes receipts; it is not a boundary
    against code running as the same user. None until it exists."""
    legacy = Path(common) / "twiggle-mcp.key"
    folder = key_folder()
    path = folder / (private_state.clone_id(common) + ".key")
    if not os.path.lexists(path):
        if not (create or os.path.lexists(legacy)):
            return None  # Reading never creates folders or keys.
        private_folder(folder)
        # Migration: the only time the old file is trusted. Carried over,
        # existing receipts stay valid.
        write_key(path, read_key(legacy) if os.path.lexists(legacy) else secrets.token_hex(32))
    private_folder(folder)
    key = read_key(path)  # Authoritative once installed.
    forget_legacy(legacy, key)
    return key


def forget_legacy(legacy, key):
    """Remove the moved key from the shared Git folder, so no copy stays where
    agents can read it. Retried on every start until it succeeds; a file that
    is unreadable or holds another value is left alone and never blocks."""
    try:
        if os.path.lexists(legacy) and read_key(legacy) == key:
            legacy.unlink()
    except (OSError, ToolError):
        pass


class Server:
    def __init__(self, directory):
        self.directory = os.path.abspath(directory)
        self.output = threading.Lock()
        self.state = threading.Lock()  # For the two below.
        self.running = set()  # Receipts with a command of this server's.
        self.cancels = {}  # {request ID: Event} for calls still being answered.
        self.request = threading.local()  # .cancelled: the Event of the call this thread answers.
        self._common = self._key = self._home = None

    # -- CLI plumbing -------------------------------------------------------

    def git(self, *args):
        # Never let the repository's own config start a filesystem monitor.
        result = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", self.directory, *args],
                                capture_output=True, check=False)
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
        env = {k: v for k, v in os.environ.items() if k not in PRIVATE_VARS and not host_secret(k)}
        if self.key():
            env["TWIGGLE_MCP_IDENTITY"] = self.key()
        return env

    def eligible(self):
        """Refuse acquisition where `work` would, before creating any metadata."""
        enabled = self.git("config", "--local", "--bool", "--default", "false", "--get", "twiggle.enabled")
        if enabled != "true":
            raise ToolError("chat workspaces are off for this clone; the user can run twiggle enable")
        if session_value("TWIGGLE_SESSION"):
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
            message, reason = complaint(stderr)
            message = message or f"twiggle exited {code}"
            if reason == "unknown_lease":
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
        args = ["work", "mcp", "--parallel"]
        if arguments.get("base"):
            args.append(f"--base={arguments['base']}")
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
        receipt = handle(seal(lease), b"TWIGGLE_MCP_IDENTITY:" + self.key(create=True).encode())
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
                "id": result["id"], "action": result["action"],
                **{name: result[name] for name in ("base", "base_ref", "base_note", "copied", "not_copied") if name in result},
                "next": "Edit and test only under path. Pass the receipt to twiggle_check, twiggle_run "
                        "and twiggle_release. Keep it out of reports and commits."}

    def twiggle_check(self, arguments):
        return scrub(self.cli("check", self.receipt(arguments)))

    def home(self):
        """The registry folder the CLI itself uses, including an older layout."""
        if self._home is None:
            from discovery import Refused
            from registry import Registry
            try:
                self._home = Registry(self.directory).home
            except Refused as error:
                raise ToolError(str(error)) from error
        return self._home

    def twiggle_run(self, arguments):
        """The task is held from before it starts until it is confirmed gone,
        with no gap, in files under the registry's holds folder for this slot
        (see Registry.holds):

        - `STEM.hold` is locked by this call until it has read the output, and
          by a relay (drain.py) that keeps only the end of the output, runs
          until no process can still write to the task's pipes (including a
          descendant that left the process group), and then writes `STEM.done`;
        - `STEM.pgid` names the task's process group until it is gone. The
          command does not start until this is published.

        While the task may still run, the slot is busy: check reports it, and
        release, reuse, removal and other commands refuse, also after this
        server restarts. A relay that stopped without `STEM.done` leaves the
        slot unresolved until a person recovers it. Nothing outside the task's
        own group is signaled."""
        receipt = self.receipt(arguments)
        with self.state:
            # Each call holds the workspace before it looks for others, so two
            # at once would each find the other and neither would run.
            if receipt in self.running:
                raise ToolError("another command is running in this workspace; wait for it to finish")
            self.running.add(receipt)
        try:
            task = self.task_files(self.cli("check", receipt)["id"])
            try:
                guard, relay, proc = self.launch(arguments, receipt, task)
                try:
                    threading.Thread(target=relay.wait, daemon=True).start()
                    return self.collect(arguments, task, relay, proc)
                finally:
                    os.close(guard)
            finally:
                self.close_task(task)
        finally:
            with self.state:
                self.running.discard(receipt)

    def task_files(self, key):
        """One new task's files, under a fresh random stem. The checked hold
        folders stay open for the task's lifetime (`close_task`), and every
        file is used only by name inside them: a folder exchanged for a link
        later never redirects the task's output or what this call reads."""
        if not re.fullmatch(r"[0-9a-f]{16}", key):
            raise ToolError("unexpected slot ID from twiggle")
        from discovery import Refused
        from registry import hold_folder

        root = self.home() / "holds"
        opened = []
        try:
            # The same checks as every reader: no links, owned by this user.
            for level in (None, key):
                with hold_folder(self.home(), level, create=True) as fd:
                    opened.append(os.dup(fd))
        except (Refused, OSError) as error:
            for fd in opened:
                os.close(fd)
            raise ToolError(f"unsafe hold folder: {error}") from error
        holds, folder = opened
        stem = f"run-{secrets.token_hex(8)}"
        files = {suffix: HoldFile(folder, f"{stem}.{suffix}", root / key / f"{stem}.{suffix}")
                 for suffix in ("hold", "out", "err", "done", "pgid")}
        return SimpleNamespace(
            key=key, stem=stem, holds=holds, folder=folder, **files,
            # Locked outside the slot's folder, then published: an unlocked hold reads as finished.
            draft=HoldFile(holds, f".{key}-{stem}.hold", root / f".{key}-{stem}.hold"),
            # This call's private draft of the group record.
            marker=HoldFile(holds, f".{key}-{stem}.pgid", root / f".{key}-{stem}.pgid"))

    @staticmethod
    def close_task(task):
        for fd in (task.holds, task.folder):
            quietly(os.close, fd)

    def launch(self, arguments, receipt, task):
        """Hold the task, start its relay, start the command and publish its group.
        Returns the locked hold's descriptor, the relay and the command. If any
        step fails, whatever started is stopped or left held: never a gap."""
        guard = task.draft.create(os.O_RDWR)
        pipes, relay, proc = [], None, None
        try:
            fcntl.flock(guard, fcntl.LOCK_EX)
            task.draft.rename(task.hold)
            pipes = [*os.pipe(), *os.pipe()]  # out read, out write, err read, err write
            # The relay writes only inside the checked slot folder, by descriptor.
            relay = subprocess.Popen([sys.executable, "-EBS", str(DRAIN), str(guard), str(pipes[0]), str(pipes[2]),
                                      str(task.folder), task.out.name, task.err.name, task.done.name],
                                     pass_fds=(guard, pipes[0], pipes[2], task.folder), stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            flags = ["--prepare"] if arguments.get("prepare") else []
            proc = subprocess.Popen([sys.executable, "-EBS", str(CLI), "-C", self.directory, "run", *flags,
                                     receipt, "--", *arguments["command"]],
                                    stdin=subprocess.DEVNULL, stdout=pipes[1], stderr=pipes[3],
                                    env={**self.env(), "TWIGGLE_MCP_HOLD": task.stem,
                                         "TWIGGLE_MCP_TIMEOUT": str(arguments.get("timeout", RUN_TIMEOUT))},
                                    start_new_session=True)
            # The CLI waits for this before it runs anything (twiggle.run_gate).
            task.marker.write_new(str(proc.pid))
            task.marker.rename(task.pgid)
        except BaseException as error:
            # Every step below runs, whatever else fails: one filesystem error
            # must never skip supervising the command or releasing the lock.
            stopped = True
            try:
                for fd in pipes:
                    quietly(os.close, fd)
                pipes = []
                quietly(task.marker.unlink, missing_ok=True)
                if proc is not None:
                    # Unpublished group: the command is still waiting at its gate. Stop it,
                    # and keep the hold until it is gone.
                    stopped = stop_group(proc, STOP_GRACE)
                if relay is not None:
                    try:
                        relay.wait(timeout=RELAY_WAIT)  # Its pipes are closed: it confirms and exits.
                    except subprocess.TimeoutExpired:
                        threading.Thread(target=relay.wait, daemon=True).start()
                else:
                    quietly(task.hold.unlink, missing_ok=True)  # Nothing started.
                quietly(task.draft.unlink, missing_ok=True)
            finally:
                quietly(os.close, guard)
            if not stopped:
                raise ToolError("could not record the command's process group, and it did not stop; "
                                "the workspace stays busy. Check twiggle_status.") from error
            if proc is not None:
                raise ToolError(f"could not record the command's process group ({error}); "
                                "it was stopped before running anything") from error
            raise
        finally:
            for fd in pipes:
                os.close(fd)
        return guard, relay, proc

    def collect(self, arguments, task, relay, proc):
        """Wait for the command and build its result. The exit code is set
        first; reading the output and cleaning up can only add warnings."""
        stopped, code = None, None
        cancelled = getattr(self.request, "cancelled", None) or threading.Event()
        deadline = time.monotonic() + arguments.get("timeout", RUN_TIMEOUT)
        while code is None and not cancelled.is_set() and (left := deadline - time.monotonic()) > 0:
            try:
                code = proc.wait(timeout=min(left, 0.5))
            except subprocess.TimeoutExpired:
                pass
        if code is None:
            stopped = stop_group(proc, STOP_GRACE)
        result = {"exit_code": code, "timed_out": code is None and not cancelled.is_set()}
        notes, cleanup = [], Cleanup()
        group_gone = stopped if stopped is not None else not group_alive(proc)
        if group_gone:
            cleanup.attempt("pgid", task.pgid.unlink, missing_ok=True)  # A gone group's record holds nothing.
        try:
            relay.wait(timeout=RELAY_WAIT)
        except subprocess.TimeoutExpired:
            pass
        saved, unreadable = read_done(task.done)
        finished = relay.poll() == 0 and saved is not None
        # Still under this call's lock: no cleanup elsewhere can remove the output first.
        unavailable = []
        for name, path in (("stdout", task.out), ("stderr", task.err)):
            try:
                result[name] = tail(path, confirmed=saved is not None and saved.get(name) == "saved")
            except (OSError, ValueError):
                result[name] = ""
                unavailable.append(name)
        lost = [name for name in ("stdout", "stderr") if saved is not None and saved.get(name) != "saved"]
        if lost:
            result["output_lost"] = lost
            notes.append(f"Twiggle could not save the command's {' and '.join(lost)} "
                         "(for example, the disk is full); what is shown may be missing its end.")
        if unavailable:
            result["output_unavailable"] = unavailable
            notes.append(f"Twiggle could not read the command's saved {' and '.join(unavailable)}.")
        if group_gone and finished:
            from registry import remove

            remove({"out": task.out, "err": task.err, "hold": task.hold, "done": task.done}, cleanup)
        elif group_gone and unreadable is not None and relay.poll() == 0:
            notes.insert(0, f"The command finished, but Twiggle could not read its output relay's "
                            f"completion record ({getattr(unreadable, 'strerror', None) or unreadable}), so it cannot "
                            "confirm all output was captured. The record is kept; a later check or "
                            "status resolves it.")
        else:
            notes.insert(0,
                "a process started by this command may still be running, possibly outside its process "
                "group. The workspace stays busy and cannot be released or reused until it exits"
                + ("" if relay.poll() in (None, 0) else
                   ", and since the output relay stopped unexpectedly, until the user confirms with "
                   "`twiggle recover BRANCH` in a terminal")
                + ". Twiggle does not stop it; check twiggle_status.")
        cleanup.report(result, "A later check or status removes it once nothing is running.")
        if notes:
            result["output_incomplete"] = True
            result["warning"] = " ".join(notes)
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
        result = valid(result)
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

    def cancel(self, params):
        """Stop a command the client no longer waits for. Reservation changes
        run to their end: stopping one halfway would need a recovery."""
        ident = params.get("requestId") if isinstance(params, dict) else None
        if isinstance(ident, (str, int)):
            with self.state:
                if ident in self.cancels:
                    self.cancels[ident].set()

    def expect(self, message):
        """Make a tool call cancellable from the moment it is read."""
        ident = message.get("id")
        if isinstance(ident, (str, int)):
            with self.state:
                return self.cancels.setdefault(ident, threading.Event())

    def respond(self, message, cancelled=None):
        reply = self.answer(message, cancelled)
        if reply is not None:
            self.send(reply)

    def answer(self, message, cancelled=None):
        if not isinstance(message, dict):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
        ident = message.get("id")
        if ident is None:
            if message.get("method") == "notifications/cancelled":
                self.cancel(message.get("params"))
            return None  # A notification, or a request nobody could receive an answer to: never act on it.
        if isinstance(ident, bool) or not isinstance(ident, (str, int)):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request id"}}
        self.request.cancelled = cancelled
        try:
            reply = {"jsonrpc": "2.0", "id": ident, "result": self.handle(message)}
        except LookupError as error:
            reply = {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"unknown method {error}"}}
        except Exception as error:  # noqa: BLE001 -- answer every request; one bug must not hang the client.
            reply = {"jsonrpc": "2.0", "id": ident, "error": {"code": -32603, "message": str(error)}}
        finally:
            if cancelled is not None:
                with self.state:
                    self.cancels.pop(ident, None)
        # MCP: no reply to a cancelled request. One that changed a reservation
        # still says what happened, for a client that reads it.
        stopped = cancelled is not None and cancelled.is_set() and (
            (message.get("params") or {}).get("name") == "twiggle_run")
        return None if stopped else reply

    def batch(self, calls):
        """Protocol 2025-03-26 lets a client send several messages as one list,
        answered by one list. They run side by side, as separate ones do."""
        replies = [None] * len(calls)

        def one(place, message, cancelled):
            replies[place] = self.answer(message, cancelled)

        workers = [threading.Thread(target=one, args=(place, *call), daemon=True) for place, call in enumerate(calls)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        replies = [reply for reply in replies if reply is not None]
        if replies:
            self.send(replies)

    def send(self, payload):
        data = json.dumps(valid(payload), separators=(",", ":")) + "\n"
        with self.output:
            sys.stdout.write(data)
            sys.stdout.flush()

    def serve(self, stream=None):
        workers = []

        def start(target, *args):
            worker = threading.Thread(target=target, args=args, daemon=True)
            worker.start()
            workers.append(worker)

        def is_call(message):
            return (isinstance(message, dict) and message.get("method") == "tools/call"
                    and message.get("id") is not None)

        for line in stream or sys.stdin.buffer:
            line = line.strip()
            if not line:
                continue
            try:
                # Always UTF-8, whatever the locale. One bad line must not end the session.
                message = json.loads(line.decode("utf-8"))
            except (ValueError, RecursionError):
                self.send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                continue
            # Long commands must not block pings or other workspaces.
            if isinstance(message, list) and message:
                start(self.batch, [(item, self.expect(item) if is_call(item) else None) for item in message])
            elif is_call(message):
                start(self.respond, message, self.expect(message))
            else:
                self.respond(message)
        for worker in workers:
            worker.join()
        return 0


def serve(directory):
    return Server(directory).serve()
