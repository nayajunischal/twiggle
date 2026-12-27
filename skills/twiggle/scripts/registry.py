"""A single writer for each Git common directory; long-running tests use separate locks."""

import copy
import fcntl
import hashlib
import hmac
import json
import os
import re
import shlex
import stat
import tempfile
from contextlib import contextmanager, suppress
from functools import cached_property
from pathlib import Path

from discovery import (
    OPERATIONS,
    Refused,
    digest,
    git,
    overlaps,
    preserved,
    profile,
    uninterrupted,
    worktrees,
)

NPM_FIELDS = ("npm_key", "npm_inode", "npm_stamp", "npm_reuse_stamp", "npm_fingerprint", "npm_context", "npm_used")
SETUP_FIELDS = ("prepared", "components", *NPM_FIELDS)


def absent(folder, name):
    try:
        os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return True
    return False


def write_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)


def reserve(path):
    """Return an open lock descriptor. Closing the last copy releases the lock."""
    stream = path.open("a")
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        stream.close()
        return None
    return stream


def remove(files, cleanup=None):
    """Remove a finished task's files: `.hold` before `.done`, and `.done` only
    once the hold is gone, so an interrupted cleanup never turns a confirmed
    finish into an unresolved one. Best effort; a later scan finishes it.
    Records what it could not remove in `cleanup` (an outcome.Cleanup)."""
    from outcome import Cleanup

    cleanup = Cleanup() if cleanup is None else cleanup
    for name, entry in files.items():
        if name not in ("hold", "done"):
            cleanup.attempt(name, entry.unlink, missing_ok=True)
    if "hold" in files and not cleanup.attempt("hold", files["hold"].unlink, missing_ok=True):
        if "done" in files:
            cleanup.keep("done", "kept until the hold is gone")
        return cleanup
    if "done" in files:
        cleanup.attempt("done", files["done"].unlink, missing_ok=True)
    return cleanup


@contextmanager
def hold_folder(home, key=None, *, create=False):
    """A descriptor for HOME/holds, or HOME/holds/KEY, reached one level at a
    time without following links, each level owned by this user. Agents can
    write in the Git folder: every reader and writer of MCP task files goes
    through here, and acts relative to the descriptor, never by path.
    FileNotFoundError if a level is missing and `create` is false."""
    import safepath

    if key is not None and not SLOT_ID.fullmatch(key):
        raise Refused("unexpected workspace ID")
    fd = safepath.open_directory(home, what="Twiggle folder")
    try:
        for name in ("holds",) if key is None else ("holds", key):
            if create:
                try:
                    os.mkdir(name, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = safepath.open_directory(name, fd, what="MCP hold folder")
            os.close(fd)
            fd = child
            if os.fstat(fd).st_uid != os.getuid():
                raise Refused("MCP hold folder belongs to another user")
        yield fd
    finally:
        os.close(fd)


class HoldFile:
    """One entry of a checked hold folder, used only by name in that folder.
    `path` is where it appears, for messages and tests; it is never opened."""

    def __init__(self, folder, name, path=None):
        self.folder, self.name = folder, name
        self.path = Path(path) if path is not None else Path(name)

    suffix = property(lambda self: self.path.suffix)
    parent = property(lambda self: self.path.parent)

    def __fspath__(self):
        return os.fspath(self.path)

    def unlink(self, missing_ok=False):
        try:
            os.unlink(self.name, dir_fd=self.folder)
        except FileNotFoundError:
            if not missing_ok:
                raise

    def read_text(self):
        return self.read_bytes(64).decode("ascii")

    def read_bytes(self, limit=1024 * 1024):
        """At most `limit` bytes of a regular file, never through a link or FIFO."""
        import safepath

        chunks, size = [], 0
        with safepath.open_file(self.folder, self.name, what="MCP task file") as (fd, _):
            while size < limit:
                chunk = os.read(fd, min(65536, limit - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
        return b"".join(chunks)

    def create(self, flags=os.O_WRONLY, mode=0o600):
        """A new file here: exclusive, never through a link."""
        return os.open(self.name, flags | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=self.folder)

    def write_new(self, text):
        with os.fdopen(self.create(), "w") as stream:
            stream.write(text)

    def rename(self, target):
        """Move this entry to `target` (a HoldFile), between checked folders."""
        os.rename(self.name, target.name, src_dir_fd=self.folder, dst_dir_fd=target.folder)

    def held(self):
        """Like Registry.held, without following a link or waiting on a FIFO."""
        import safepath

        try:
            with safepath.open_file(self.folder, self.name, what="MCP task file") as (fd, _):
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except FileNotFoundError:
            return False
        except BlockingIOError:
            return True
        return False


REGISTRY_LIMIT = 16 * 1024 * 1024
SLOT_ID = re.compile(r"[0-9a-f]{16}")
SEALED = "sha256:"


def bounded_json(stream, what):
    """Parse at most REGISTRY_LIMIT bytes of JSON from a binary stream."""
    raw = stream.read(REGISTRY_LIMIT + 1)
    if len(raw) > REGISTRY_LIMIT:
        raise Refused(f"{what} is too large")
    try:
        return json.loads(raw)
    except ValueError as error:
        raise Refused(f"{what} is not valid JSON") from error


def read_registry(file):
    """A validated snapshot of the registry file; never touches a live Registry.
    Agents can write in the Git folder: a huge or odd file is refused, and
    slot IDs, which name files, are checked before any use."""
    with open(file, "rb") as stream:
        data = bounded_json(stream, "registry")
    if (not isinstance(data, dict) or data.get("version") != 1
            or not isinstance(data.get("slots"), dict)):
        raise Refused("unknown registry format")
    if not all(SLOT_ID.fullmatch(key) and isinstance(slot, dict) and isinstance(slot.get("path"), str)
               for key, slot in data["slots"].items()):
        raise Refused("registry holds an invalid workspace entry; inspect .git/twiggle/registry.json")
    return data


class Sealed(str):
    """A lease exactly as the registry stores it. Only code that read it from
    the registry makes one; it is matched as it is, never hashed again. A
    command-line or MCP argument is always a plain string, so a stored value
    copied out of the registry file is not a usable lease."""


def seal(token):
    """What the registry keeps instead of a lease: its digest, so reading the
    registry file never reveals a token that releases or runs in a workspace."""
    return Sealed(SEALED + hashlib.sha256(token.encode()).hexdigest())


def lease_matches(stored, token):
    if isinstance(token, Sealed):
        candidate = token
    elif stored.startswith(SEALED):
        candidate = seal(token)
    else:
        candidate = token  # A raw lease saved by an older version, until it is released.
    return hmac.compare_digest(stored.encode(), candidate.encode())


class BranchChanged(Refused):
    """The checkout passed identity checks but is on another local branch."""

    code, then = "branch_changed", ("twiggle", "status")

    def __init__(self, branch):
        super().__init__("branch changed since acquisition; inspect the checkout")
        self.branch = branch


class Registry:
    # Only `sync` may resume its own interrupted filesystem transaction.
    recovering_sync = False

    def __init__(self, directory, base=None):
        if any(os.getenv(key) for key in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE",
                                         "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")):
            raise Refused("unset Git directory and index overrides first")
        # One Git invocation also pins an explicit base.
        revision = ["--verify", "--end-of-options", f"{base}^{{commit}}"] if base is not None else []
        paths = git(directory, "rev-parse", "--path-format=absolute", "--show-toplevel",
                    "--git-common-dir", *revision).split("\n")
        self.resolved = paths.pop() if revision else None
        if len(paths) == 2:
            root, common = paths
        else:  # Paths containing newlines: disambiguate.
            root = git(directory, "rev-parse", "--show-toplevel")
            common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
        self.root = Path(root)
        self.home = Path(common).resolve() / "twiggle"
        # Keep existing leases, live permits and worktree markers in the same lock domain.
        legacy = self.home.with_name("patch-env")
        if os.path.lexists(legacy):
            if os.path.lexists(self.home):
                raise Refused("two workspace registries found; reconcile reservations before use")
            self.home = legacy
        if self.home.is_symlink():
            raise Refused("registry cannot be a symlink")
        self.file = self.home / "registry.json"
        self._turns = {}  # Locks on the slots this process is moving, by ID.

    @cached_property
    def cacheable(self):
        # Replacement refs change content without changing a commit's ID.
        # rev-parse --glob walks unrelated loose refs. Query just this namespace
        # and only for commands that actually need to read or publish a cache.
        return "GIT_REPLACE_REF_BASE" not in os.environ and not git(
            self.root, "for-each-ref", "--count=1", "--format=%(refname)", "refs/replace/")

    def committed(self, commit, *, for_publication=False):
        """One bounded cache of immutable inputs. Never cache refs or working files."""
        cache = self.home / "inputs.json"
        if (not for_publication and not cache.exists()) or not self.cacheable:
            return profile(self.root, commit)
        # Bump the format when manifest recognition or fingerprint semantics change.
        key = f"1:{commit}"
        try:
            data = json.loads(cache.read_text())
            if data["key"] == key and data["checksum"] == digest([key, data["profile"]]):
                return data["profile"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        result = profile(self.root, commit)
        self._discovered = {"key": key, "profile": result, "checksum": digest([key, result])}
        return result

    def publish_inputs(self):
        # Discovery is read-only until a reservation or prewarm succeeds.
        if hasattr(self, "_discovered"):
            write_json(self.home / "inputs.json", self._discovered)

    @contextmanager
    def locked(self, read_only=False, *, load=True, blocking=True):
        """Queue-only writers can defer loading the journal until they win a permit."""
        lock = self.home / "registry.lock"
        if not read_only:
            self.home.mkdir(exist_ok=True, mode=0o700)
        if read_only and not lock.exists():
            if self.file.exists():
                raise Refused("registry lock file missing")
            if load:
                self.load()
            yield
            return
        with lock.open("r" if read_only else "a") as stream:
            mode = fcntl.LOCK_SH if read_only else fcntl.LOCK_EX
            fcntl.flock(stream, mode if blocking else mode | fcntl.LOCK_NB)
            if load:
                self.load()
            yield

    def load(self):
        # Most writer critical sections only need the journal, not a Git subprocess.
        self._trees = None
        self.slots = {}
        self.history = []
        self.totals = {}
        self.activity = {}
        if self.file.exists():
            data = read_registry(self.file)
            self.slots = data["slots"]
            self.history = data.get("npm_demand", [])
            self.totals = data.get("deps_totals", {})
            self.activity = data.get("activity", {})

    @property
    def trees(self):
        if self._trees is None:
            self.refresh_trees()
        return self._trees

    def refresh_trees(self):
        self._trees = worktrees(self.root)

    @property
    def primary(self):
        return Path(next(iter(self.trees)))

    def unsupported(self):
        """Why chats can't start tasks here, or None. Git lists its own folder
        rather than a checkout first for these layouts."""
        first, info = next(iter(worktrees(self.root).items()))
        if "bare" in info or not os.path.lexists(os.path.join(first, ".git")):
            return ("chat workspaces need an ordinary clone. This is a submodule, a bare repository with worktrees, "
                    "or a clone with a separate Git folder")
        return None

    def pool_folder(self, *, create=False):
        repo_id = hashlib.sha256(os.fsencode(self.home)).hexdigest()[:12]
        parent = self.primary.parent / f".{self.home.name}-{repo_id}"
        if create:
            parent.mkdir(mode=0o700, exist_ok=True)
        # The name is predictable. Only trust an existing folder of ours.
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise Refused(f"pool folder {str(parent)!a} is occupied, linked, not yours or writable by others")
        return parent

    def missing_registration(self, key, path, slot, info):
        """Git either pruned the registration or still identifies this missing tree."""
        import safepath

        if info is None:
            # A surviving admin directory could mean the tree moved or was repaired.
            with safepath.directory(self.home.parent) as common:
                if absent(common, "worktrees"):
                    return True
                with safepath.directory(self.home.parent, "worktrees") as folder:
                    return absent(folder, key)
        if not info.get("prunable") or "locked" in info or "bare" in info:
            return False
        if "branch" in info:
            if "detached" in info or info["branch"] != "refs/heads/" + slot["branch"]:
                return False
        elif not info.get("detached") or info.get("HEAD") != slot["head"]:
            return False
        with safepath.directory(self.home.parent, "worktrees/" + key) as folder:
            if set(os.listdir(folder)).intersection((*OPERATIONS, "locked", "HEAD.lock")):
                return False
            if "branch" in info and HoldFile(folder, "HEAD").read_bytes() != os.fsencode("ref: " + info["branch"] + "\n"):
                return False
            return (HoldFile(folder, f"{self.home.name}-id").read_text() == key
                    and HoldFile(folder, "gitdir").read_bytes() == os.fsencode(path / ".git") + b"\n")

    def reclaimable(self, key, slot):
        """Read-only proof for forgetting a missing, previously released checkout."""
        import safepath

        if (slot.get("lease", True) is not None or slot.get("owner", True) is not None
                or any(name in slot for name in ("borrowed", "pending", "chat", "source", "agent",
                                                 "original_branch", "original_head", "displaced"))
                or not isinstance(slot.get("branch"), str) or not slot["branch"]
                or not isinstance(slot.get("head"), str)
                or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", slot["head"])):
            return False
        try:
            path = self.pool_folder() / key
            admin = self.home.parent / "worktrees" / key
            if slot.get("path") != str(path) or slot.get("gitdir") != str(admin):
                return False
            # A missing parent, denied lookup or dangling link isn't a missing leaf.
            with safepath.directory(path.parent) as folder:
                if not absent(folder, key):
                    return False
            with safepath.directory(self.home) as home:
                if any(HoldFile(home, name).held() for name in (f"{key}.run", f"{key}.host", f"wait-{key}.json")):
                    return False
            try:
                with hold_folder(self.home, key) as folder:
                    if os.listdir(folder):  # Don't resolve or clean up MCP holds during preflight.
                        return False
            except FileNotFoundError:
                pass
            info = self.trees.get(str(path))
            if not self.missing_registration(key, path, slot, info):
                return False
            # A user may have switched back after release and committed more work.
            # Require that exact branch and tip to preserve the released commit.
            branch = info.get("branch") if info else None
            ref = git(self.root, "--no-replace-objects", "for-each-ref", "--count=1",
                      "--contains=" + slot["head"], "--format=%(refname) %(objectname)", branch or "refs/heads/")
            if branch and ref != f"{branch} {info.get('HEAD')}":
                return False
            with safepath.directory(self.pool_folder()) as folder:
                return ref.startswith("refs/heads/") and absent(folder, key)
        except (OSError, Refused, ValueError):
            return False

    def save(self):
        write_json(self.file, {"version": 1, "slots": self.slots, "npm_demand": self.history,
                               "deps_totals": self.totals, "activity": self.activity})

    def begin_setup(self, slot, part=None):
        """An interrupted or failed install must not inherit a previous success."""
        self.invalidate_setup(slot, part)
        self.save()

    @staticmethod
    def invalidate_setup(slot, part=None):
        slot.pop("prepared", None)
        if part is None:
            slot.pop("components", None)
        else:
            kind, _, scope = part.partition(":")
            marks = slot.get("components", {})
            for key in list(marks):
                other, _, directory = key.partition(":")
                if kind == other and overlaps(scope, directory):
                    del marks[key]
        if part in (None, "node"):
            for field in NPM_FIELDS:
                slot.pop(field, None)

    def begin(self, key, slot, operation, *, reclaim=()):
        """Caller holds the writer lock. Pending slots are exclusive, even after a crash."""
        if "displaced" in slot:
            raise Refused("unfinished workspace recovery; inspect the registry")
        self.take_turn(key)
        pending = {**slot, "pending": operation}
        if operation != "sync":  # Which keeps its own journal.
            # What recovery puts back. A copy: callers go on to edit the slot itself.
            pending["previous"] = copy.deepcopy(self.slots.get(key))
        if reclaim:
            # One journal write swaps the missing records for the new reservation.
            # Keep the originals until Git has actually created the checkout.
            pending["displaced"] = {old: self.slots.pop(old) for old in reclaim}
        self.slots[key] = pending
        try:
            self.save()
        except BaseException:
            self.end_turn(key)
            raise
        return pending

    def finish(self, key, pending, replacement, *, counts=None):
        """Compare and replace just our entry, preserving concurrent reservations."""
        try:
            with self.locked():
                if self.slots.get(key) != pending:
                    raise Refused("reservation changed during transition; inspect the checkout")
                if replacement is None:
                    displaced = pending.get("displaced", {})
                    if displaced.keys() & self.slots.keys():
                        raise Refused("workspace ID reused during transition")
                    self.slots.update(displaced)
                    del self.slots[key]
                else:
                    self.slots[key] = replacement
                for name, count in (counts or {}).items():
                    self.activity[name] = self.activity.get(name, 0) + count
                self.save()
                if not (replacement or {}).get("pending"):
                    self.end_turn(key, unlink=True)
        except (Refused, OSError):
            self.end_turn(key)  # Nobody is moving this slot any more; it may need recovery.
            raise

    def turn_lock(self, key):
        """Held by the process moving a slot. A pending slot without it was interrupted."""
        return self.home / f"{key}.turn"

    def take_turn(self, key):
        """Caller holds the writer lock. The turn ends in `finish`, when a
        rollback gives up, or when this process ends."""
        turn = reserve(self.turn_lock(key))
        if turn is None:
            raise Refused("another Twiggle command is still changing this workspace", code="workspace_busy",
                          then=("twiggle", "status"))
        self._turns[key] = turn

    def end_turn(self, key, *, unlink=False):
        """`unlink` needs the writer lock: then nobody can be about to take the file."""
        turn = self._turns.pop(key, None)
        if turn:
            with turn, suppress(OSError):
                if unlink:
                    self.turn_lock(key).unlink(missing_ok=True)

    def unfinished(self, key, slot):
        """The refusal for a pending slot nobody can use now, with the way out if there is one."""
        if self.held(self.turn_lock(key)):
            return Refused("another Twiggle command is still changing this workspace", code="workspace_busy",
                           then=("twiggle", "status"))
        if slot["pending"] == "sync":
            return Refused("interrupted transition; run the same twiggle sync again to recover",
                           code="interrupted_sync")
        return Refused(f"interrupted transition; {self.recovery_hint(key, slot)}", code="needs_recovery",
                       ask_user=self.recovery(key, slot))

    def recoverable(self, key, slot):
        """True if only `twiggle recover` can free this slot: its transition was
        interrupted, or it is reserved and its folder is gone."""
        if slot.get("pending"):
            return slot["pending"] != "sync" and not self.held(self.turn_lock(key))
        path = Path(slot["path"])
        return bool(slot.get("lease") and not slot.get("borrowed")
                    and path.parent.is_dir() and not os.path.lexists(path))

    @staticmethod
    def recovery(key, slot):
        return "twiggle", "recover", slot.get("branch") or key

    @staticmethod
    def recovery_hint(key, slot):
        return f"run {shlex.join(Registry.recovery(key, slot))} in a separate terminal"

    @contextmanager
    def switching(self, key, pending, previous, before, undo=None):
        """Git runs outside the writer lock. On failure, clear the journal only
        if Git didn't move or `undo()` returns True: it put everything back."""
        try:
            yield
        except (Refused, OSError, ValueError, KeyError, KeyboardInterrupt) as error:
            with uninterrupted():
                self.roll_back(key, pending, previous, before, undo, error)
            raise

    def roll_back(self, key, pending, previous, before, undo, error):
        with self.locked(read_only=True):
            if self.slots.get(key) != pending:
                return  # The change was saved before the failure: it stands.
        path = pending["path"]
        try:
            if getattr(error, "git_running", False):
                raise Refused("Git is still changing this workspace")
            after = worktrees(self.root).get(path)
            unmoved = before == after and (before or not os.path.lexists(path))
            restored = undo() if undo else unmoved
        except (Refused, OSError):
            restored = False  # The first failure is the one to report.
        if not restored:
            self.end_turn(key)  # The journal stays pending until someone recovers it.
            return
        try:
            self.finish(key, pending, previous)
        except (Refused, OSError) as rollback:
            # The journal stays pending; report both failures, not just the rollback.
            reason = getattr(rollback, "strerror", None) or rollback
            raise Refused(f"{error or 'interrupted'}; then Twiggle could not clear the transition record "
                          f"({reason})") from error

    def lookup(self, token):
        for key, slot in self.slots.items():
            if token and slot.get("lease") and lease_matches(slot["lease"], token):
                if slot.get("pending") and not self.resuming_sync(slot):
                    raise self.unfinished(key, slot)
                return key, slot
        raise Refused("unknown or expired lease; do not use the old workspace path", code="unknown_lease",
                      then=("twiggle", "current", "--all"))

    def resuming_sync(self, slot):
        return self.recovering_sync and slot.get("pending") == "sync"

    def find_lease(self, token):
        key, slot = self.lookup(token)
        self.confirm_branch(key, slot)
        return key, slot

    def confirm_branch(self, key, slot):
        info = self.identify(key, slot)
        if info.get("branch") != "refs/heads/" + slot["branch"]:
            if info.get("branch", "").startswith("refs/heads/"):
                raise BranchChanged(info["branch"].removeprefix("refs/heads/"))
            raise Refused("branch changed since acquisition; inspect the checkout", code="branch_changed",
                          then=("twiggle", "status"))
        return info

    def identify(self, key, slot, *, check_idle=False):
        """A directory name alone is insufficient: another tool could replace the tree."""
        path = Path(slot["path"])
        info = self.trees.get(str(path))
        if slot.get("pending") and not self.resuming_sync(slot):
            raise self.unfinished(key, slot)
        if not info or not path.is_dir():
            if not slot.get("borrowed") and not path.parent.is_dir():
                raise Refused(f"missing worktree: its folder {str(path.parent)!a} is gone. If it is on a disk that isn't "
                              "mounted, mount it. If it was deleted, make an empty one with "
                              f"{shlex.join(['mkdir', '-m', '700', str(path.parent)])}, then "
                              f"{self.recovery_hint(key, slot) if slot.get('lease') else 'try again'}",
                              code="needs_recovery")
            if slot.get("lease") and not slot.get("borrowed"):
                raise Refused(f"missing worktree; {self.recovery_hint(key, slot)}", code="needs_recovery",
                              ask_user=self.recovery(key, slot))
            raise Refused("missing worktree")
        if info.get("locked") or info.get("prunable") or path.resolve() != path:
            raise Refused("worktree locked, prunable or moved")
        gitdir = Path(slot["gitdir"])
        flags = ("rev-parse", "--show-toplevel", "--absolute-git-dir")
        expected = f"{path}\n{gitdir}"
        saved = False
        if check_idle and slot.get("branch"):
            # Query one ref, not every loose branch in a long-lived pool.
            # Git can expand even refs/heads/X to a tag if the branch is
            # gone. Require the canonical name as well as the object ID.
            ref = "refs/heads/" + slot["branch"]
            result = git(path, *flags, "--revs-only", ref, "--symbolic-full-name", ref)
            saved = result == f"{expected}\n{slot['head']}\n{ref}"
        if not saved and git(path, *flags) != expected:
            raise Refused("worktree registration changed")
        if not slot.get("borrowed"):
            marker = gitdir / f"{self.home.name}-id"
            if path == self.primary or marker.is_symlink() or not marker.is_file() or marker.read_text() != key:
                raise Refused("cannot prove pool ownership")
        if check_idle:
            if not info.get("detached") or info["HEAD"] != slot["head"]:
                raise Refused("idle checkout moved to a different branch or commit")
            if not saved:
                # A branch may have advanced, or only a remote ref may preserve it.
                preserved(path, slot["head"], prewarmed=slot.get("branch") is None)
        return info

    def command_lock(self, key):
        return self.home / f"{key}.run"

    def host_lock(self, key):
        return self.home / f"{key}.host"

    def host_busy(self, key):
        return self.held(self.host_lock(key))

    def busy(self, key):
        return self.held(self.command_lock(key)) or self.lingering(key)

    HOLD = re.compile(r"(run-[0-9a-f]{16})\.(hold|pgid|done|out|err)(-new)?")

    def holds(self, key, own=None):
        """{stem: "active" | "unresolved"} for MCP tasks that may still have
        processes in this slot (see mcp_server.twiggle_run):

        - `STEM.hold` stays locked while the server or the output relay runs;
        - `STEM.pgid` names the task's process group until it is gone;
        - `STEM.done` is written by the relay only after both output streams
          ended, so no process can still write them. An unlocked hold without
          it means the relay stopped early: a writer may survive, and only a
          person can confirm otherwise (`twiggle recover`);
        - `.out`/`.err` locked by their writers, without a hold, come from an
          earlier revision of this format and count while locked.

        Resolved tasks are removed, by exact file name only. `own` names the
        caller's own task. Nothing here signals a process."""
        try:
            with hold_folder(self.home, key) as folder:
                return self._holds(folder, self.home / "holds" / key, own)
        except FileNotFoundError:
            return {}

    def _holds(self, folder, where, own):
        stems = {}
        for name in os.listdir(folder):
            match = self.HOLD.fullmatch(name)
            if match:
                stems.setdefault(match[1], {})[match[2] + (match[3] or "")] = HoldFile(folder, name, where / name)
        states = {}
        for stem, files in stems.items():
            if stem == own:
                continue
            state = None
            if "pgid" in files:
                try:
                    os.killpg(int(files["pgid"].read_text()), 0)
                    state = "active"
                except ProcessLookupError:
                    pass
                except (OSError, ValueError, Refused):
                    state = "active"  # Unknown: keep the slot busy.
            if "hold" in files:
                if files["hold"].held():
                    state = "active"
                elif state is None and "done" not in files:
                    state = "unresolved"
            elif any(files[name].held() for name in ("out", "err") if name in files):
                state = "active"
            if state:
                states[stem] = state
            else:
                remove(files)
        return states

    def lingering(self, key, own=None):
        return bool(self.holds(key, own))

    def clear_unresolved(self, key):
        """After a person confirmed that no process of the task remains."""
        unresolved = [stem for stem, state in self.holds(key).items() if state == "unresolved"]
        if unresolved:
            with hold_folder(self.home, key) as folder:
                for stem in unresolved:
                    HoldFile(folder, f"{stem}.hold", self.home / "holds" / key / f"{stem}.hold").unlink(
                        missing_ok=True)
        self.holds(key)  # Its remaining files no longer hold anything: remove them.

    @staticmethod
    def held(path):
        """Probe an exclusive writer without creating files or blocking other readers."""
        try:
            with path.open("rb") as stream:
                fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except FileNotFoundError:
            return False
        except BlockingIOError:
            return True
        return False
