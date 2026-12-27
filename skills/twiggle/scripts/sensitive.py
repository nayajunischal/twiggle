"""Opt-in, rename-only custody of individually ignored sensitive files."""

import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from functools import lru_cache
from itertools import chain
from pathlib import Path

import safepath
from discovery import CACHES, Refused, allowed_ignored, git, sensitive_name
from outcome import Cleanup, Partial, quietly
from registry import write_json

POLICY = "sensitive.json"
LIMIT = 16384
MAX_PATHS = 64
BACKUP = re.compile(r"[0-9a-f]{12}-[0-9a-f]{16}-[0-9a-f]{16}")


def validate(paths):
    if not isinstance(paths, list) or len(paths) > MAX_PATHS:
        raise Refused(f"expected up to {MAX_PATHS} exact sensitive file paths")
    for name in paths:
        # Unlike component selectors, these paths are literal arguments. A comma
        # or colon in a filename has no special meaning, even to Git.
        if (not isinstance(name, str) or not name.isprintable() or any(c in name for c in "\\*?[]")
                or re.match(r"^[A-Za-z]:/", name)
                or any(p in ("", ".", "..", ".git") or p in CACHES for p in name.lower().split("/"))):
            raise Refused("use exact relative file paths outside caches, without wildcards")
    return sorted(set(paths))


def policy_file(reg):
    """This clone's approved list, outside the project and its .git folder,
    where agents can write. A link or a shared folder is refused."""
    import private_state

    folder = private_state.state_home() / "sensitive-policies"
    try:
        private_state.private_folder(folder)
    except private_state.UnsafeFolder as error:
        raise Refused(f"unsafe sensitive file policy folder: {error}") from error
    return folder / (private_state.clone_id(reg.home.parent) + ".json")


def read_policy(path):
    """(vault, paths, copies) from one owner-only file, or None if there is none."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_size > LIMIT):
                raise Refused("unsafe sensitive file policy")
            data = json.loads(stream.read(LIMIT + 1))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as error:
        raise Refused("unreadable sensitive file policy") from error
    if (not isinstance(data, dict) or not isinstance(data.get("vault"), str)
            or not re.fullmatch(r"[a-f0-9]{32}", data["vault"])):
        raise Refused("invalid sensitive file policy")
    return data["vault"], validate(data.get("paths")), validate(data.get("copies", []))


def policy(reg):
    """Only the private policy approves anything. A list that an older
    version kept in the shared Git folder is never trusted: agents could
    have rewritten it."""
    return read_policy(policy_file(reg)) or (None, [], [])


def legacy(reg):
    """The list an older version kept in .git/twiggle, if it still reads as
    one: shown for review, never used to approve a file."""
    try:
        return read_policy(reg.home / POLICY)
    except Refused:
        return None


def private(directory, *, create=False):
    if create:
        directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Refused("expected an owner-only backup directory without links")
    return directory


def vault(reg, name, *, create=False):
    root = Path.home().resolve() / ".twiggle-backups"
    if any(root == Path(p) or Path(p) in root.parents for p in reg.trees):
        raise Refused("backup storage must be outside the project and its worktrees")
    private(root, create=create)
    return private(root / name, create=create)


def owned_regular(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
        raise Refused("expected an owner-held regular sensitive file without links")
    return info


def regular(path):
    return owned_regular(path.lstat())


SOURCE = "sensitive file parent"


def source_info(root, relative):
    with safepath.parent(root, relative, what=SOURCE) as (directory, name):
        return owned_regular(safepath.lstat_at(directory, name))


def check_approval(root, paths):
    """A task-only path can be absent here. Release checks the actual worktree independently."""
    present = set()
    for path in paths:
        try:
            source_info(root, path)
        except FileNotFoundError:
            continue
        present.add(path)
    # Literal pathspecs, including names starting with '-'. Also catches tracked
    # files missing on disk. Don't read file contents or run project commands.
    tracked = git(root, "--literal-pathspecs", "ls-files", "-z", "--cached", "--", *paths)
    if tracked:
        first = tracked.partition("\0")[0]
        raise Refused(f"tracked file in the primary checkout: {first!a}")
    if present:
        # --directory reports the parent instead of its children when an
        # entire tree is ignored, matching release's --ignored=matching.
        ignored = git(root, "--literal-pathspecs", "ls-files", "-z", "--others", "--ignored",
                      "--directory", "--exclude-standard", "--", *sorted(present))
        missing = present.difference(ignored.split("\0"))
        if missing:
            raise Refused(f"non-ignored file or whole ignored directory in the primary checkout: {min(missing)!a}")


def copy_in(reg, path):
    """Give a new task its own copy of each file approved with `sensitive copy`.

    Return what was copied, and why anything wasn't. The task is already
    reserved, so nothing here may fail it."""
    import private_state

    copied, skipped = [], {}
    if path == reg.primary or not os.path.lexists(private_state.state_home() / "sensitive-policies"):
        return copied, skipped
    try:
        names = policy(reg)[2]
    except (OSError, Refused) as error:
        return [], {"(all)": str(error)}
    for name in names:
        try:
            # The task's commit can predate the ignore rule. Never leave a secret where `git add` takes it.
            git(path, "check-ignore", "-q", "--", name)
        except Refused:
            skipped[name] = "Git does not ignore it in this task's commit"
            continue
        try:
            with safepath.parent(reg.primary, name, what=SOURCE) as (source, last), \
                    safepath.open_file(source, last, what="sensitive file") as (original, info), \
                    safepath.parent(path, name, what=SOURCE) as (target, last):
                owned_regular(info)
                fd = os.open(last, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=target)
                try:
                    with os.fdopen(fd, "wb") as output, os.fdopen(os.dup(original), "rb") as stream:
                        shutil.copyfileobj(stream, output)
                except BaseException:
                    os.unlink(last, dir_fd=target)
                    raise
            copied.append(name)
        except FileExistsError:
            skipped[name] = "the task's folder already has this file"
        except (OSError, Refused) as error:
            skipped[name] = getattr(error, "strerror", None) or str(error)
    return copied, skipped


def same_as_primary(reg, root, relative):
    """True if a task never changed its copy: the primary checkout still has the same bytes."""
    try:
        with safepath.parent(root, relative, what=SOURCE) as (first, name), \
                safepath.open_file(first, name) as (one, info), \
                safepath.parent(reg.primary, relative, what=SOURCE) as (second, name), \
                safepath.open_file(second, name) as (two, other):
            if info.st_size != other.st_size or os.path.samestat(info, other):
                return False
            with os.fdopen(os.dup(one), "rb") as mine, os.fdopen(os.dup(two), "rb") as theirs:
                while block := mine.read(1 << 16):
                    if block != theirs.read(1 << 16):
                        return False
            return True
    except (OSError, Refused):
        return False


def require_approval(reg, root, files, vault_name, approved):
    """One prompt for all new credentials. Don't suggest approving other ignored files blindly."""
    pending = sorted(path for path in files if str(path) not in approved)
    if not pending:
        return
    recognized, other = [], []
    for path in pending:
        try:
            validate([str(path)])
            source_info(root, path)
        except Refused as error:
            raise Refused(f"ignored files need review before reuse or removal: {str(path)!a}; {error}",
                          code="ignored_files") from error
        (recognized if sensitive_name(path.name) else other).append(str(path))
    lines = ["ignored files need review before reuse or removal"]
    if recognized:
        for path in recognized[:MAX_PATHS]:
            kind = "environment" if Path(path).name.lower().startswith(".env") else "credential"
            lines.append(f"unapproved {kind} file: {path!a}")
        if len(recognized) + len(approved) <= MAX_PATHS:
            lines.append("To approve private plaintext backups on future releases, run in the primary checkout:")
            lines.append(shlex.join(["twiggle", "sensitive", "add", "--", *recognized]))
        else:
            lines.append(f"Approval limit: {MAX_PATHS} paths per clone. Review twiggle sensitive show.")
    if other:
        lines.append("Other ignored files: " + ", ".join(ascii(p) for p in other[:10]))
        if len(other) > 10:
            lines.append(f"and {len(other) - 10} more; see git status --short --ignored=matching")
        lines.append("For custom secrets only, approve exact paths with twiggle sensitive add -- PATH ...")
    if vault_name is None and legacy(reg):
        lines.append("an older version's list is no longer used, see twiggle sensitive show")
    raise Refused("\n".join(lines), code="ignored_files")


def stamp(relative, info, device=None):
    """Detect a replaced or edited backup without hashing its contents. The
    filesystem's device number is left out: it can change at every mount."""
    fields = [str(relative), *([] if device is None else [device]), info.st_ino, info.st_size, info.st_mtime_ns]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()[:16]


@lru_cache(maxsize=1)
def devices():
    """Every device number a local filesystem is likely to have had."""
    return [*(os.makedev(0, minor) for minor in range(1 << 16)),
            *(os.makedev(major, minor) for major in range(1, 512) for minor in range(256))]


found_devices = []  # Backups made together were on the same one.


def unchanged(relative, info, expected):
    """True if this file is the one a backup ID was made for. Older IDs include
    the device number at the time, so look for one that fits."""
    if stamp(relative, info) == expected:
        return True
    for device in chain([info.st_dev], found_devices, devices()):
        if stamp(relative, info, device) == expected:
            if device not in found_devices:
                found_devices.append(device)
            return True
    return False


def label_path(folder):
    return folder.with_name(folder.name + ".json")


def write_label(folder, data):
    """Owner-only record of which task a backup came from, beside it in the vault."""
    fd = os.open(label_path(folder), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(data, stream)


LABEL_FIELDS = {"branch", "workspace", "released"}
WORKSPACE = re.compile(r"[0-9a-f]{16}")
LABEL_LIMIT = 65536  # Room for any branch Git accepts, JSON-escaped.
FORBIDDEN = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]|\.\.|@\{")


def valid_branch(name):
    """True only for a literal branch name that `git check-ref-format --branch`
    returns unchanged, as acquisition requires: the same characters and
    component rules, and no length limit Git does not have. HEAD, which older
    Git versions allowed, counts as invalid: unverifiable means untrusted."""
    if (not isinstance(name, str) or name in ("", "HEAD") or name.startswith("-")
            or FORBIDDEN.search(name) or name.endswith(".")):
        return False
    return all(part and not part.startswith(".") and not part.endswith(".lock") for part in name.split("/"))


def unique_keys(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate key")
    return data


def parse_label(path):
    """A label's fields, or None unless it is exactly what write_label writes:
    a small, single-link, owner-only regular file holding every field, each
    of its type and form, with no duplicate keys. Only such a file is ever
    removed or trusted for attribution; anything else stays for review."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                    or info.st_mode & 0o077 or info.st_size > LABEL_LIMIT):
                return None
            data = json.loads(stream.read(LABEL_LIMIT + 1), object_pairs_hook=unique_keys)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or set(data) != LABEL_FIELDS:
        return None
    branch, workspace, released = data["branch"], data["workspace"], data["released"]
    if (not valid_branch(branch) or not isinstance(workspace, str) or not WORKSPACE.fullmatch(workspace)
            or isinstance(released, bool) or not isinstance(released, int) or released < 0):
        return None
    return data


def read_label(folder):
    """{"branch", "workspace", "released"} when a valid label is recorded, else {}
    (older backups, or a label kept for review)."""
    return parse_label(label_path(folder)) or {}


def secure(dir_fd, name, info):
    """Make an approved source owner-only before it moves, so a moved backup is
    always one `restore` accepts. Opens without following links and never reads."""
    if not info.st_mode & 0o077:
        return info
    with safepath.open_file(dir_fd, name, what="sensitive file") as (fd, opened):
        if not os.path.samestat(info, opened):
            raise Refused("sensitive file changed before backup")
        os.fchmod(fd, 0o600)
        return os.fstat(fd)


def unwind(folder, target):
    """Remove only the empty directories this attempt created; never a payload."""
    for parent in target.parents:
        try:
            parent.rmdir()
        except FileNotFoundError:
            pass  # Not created yet: keep going up to the backup's own folder.
        except OSError:
            return  # Not empty, or not ours to remove.
        if parent == folder:
            return


def preserve(reg, root, files, head, origin=None, outputs=()):
    """Recheck approval and all sources before moving any. Never read a payload.

    Files move one at a time. If one cannot move, the backups already made are
    named in the error, and nothing this attempt created stays behind empty.
    `origin` ({"branch", "workspace"}) is recorded privately beside each backup,
    so the owner can tell same-commit backups apart without opening them.
    Return backup IDs and the paths to protect during output archiving."""
    with reg.locked():
        name, approved, copies = policy(reg)
        # An ignore rule can change from one file to its entire parent.
        # Never silently put an approved secret into a build archive.
        protected = [p for p in map(Path, approved) if any(p.is_relative_to(output) for output in outputs)]
        if protected and files:
            from artifacts import check_protected

            check_protected(root, protected)  # Before the first sensitive file can move.
        files = [p for p in files if str(p) in approved or
                 not allowed_ignored(root, p, removing=False, managed_npm=False)]
        if not files:
            return [], protected
        require_approval(reg, root, files, name, approved)
        # A copy the task never changed isn't worth a backup: the original is still there.
        extra = [p for p in files if str(p) in copies and same_as_primary(reg, root, p)]
        for relative in extra:
            with safepath.parent(root, relative, what=SOURCE) as (directory, last):
                owned_regular(safepath.lstat_at(directory, last))
                os.unlink(last, dir_fd=directory)
        if extra:
            print(f"twiggle: removed unchanged copies of files from your checkout: {', '.join(map(ascii, map(str, extra)))}",
                  file=sys.stderr)
        files = [p for p in files if p not in extra]
        if not files:
            return [], protected
        store = vault(reg, name)
        # Every source is reached from the checkout one folder at a time without
        # following links, and acted on through that folder's descriptor: a
        # folder swapped for a link between the checks and the move fails
        # instead of leading outside the checkout.
        sources = {}
        for relative in files:
            info = source_info(root, relative)
            if info.st_dev != store.stat().st_dev:
                raise Refused("sensitive file and private storage must be on the same filesystem")
            sources[relative] = info
        for relative, info in sources.items():
            with safepath.parent(root, relative, what=SOURCE) as (directory, name):
                sources[relative] = secure(directory, name, info)  # Before any move: nothing to recover yet.
        saved = []
        for relative, info in sources.items():
            backup = f"{head[:12]}-{secrets.token_hex(8)}-{stamp(relative, info)}"
            folder = store / backup
            target = folder / relative
            moved = False
            try:
                folder.mkdir(mode=0o700)
                if origin:
                    write_label(folder, {**origin, "released": int(time.time())})
                parent = folder
                for part in target.relative_to(folder).parts[:-1]:
                    parent /= part
                    parent.mkdir(mode=0o700)
                with safepath.parent(root, relative, what=SOURCE) as (directory, name):
                    if stamp(relative, owned_regular(safepath.lstat_at(directory, name))) != stamp(relative, info):
                        raise Refused("sensitive file changed before backup")
                    with safepath.directory(target.parent, what="private backup folder") as destination:
                        safepath.rename_at(directory, name, destination, target.name)
                        moved = True
                        after = safepath.lstat_at(destination, target.name)
                if not os.path.samestat(info, owned_regular(after)) or after.st_mode & 0o077:
                    raise Refused("sensitive file changed during backup; inspect private storage")
            except (OSError, Refused) as error:
                if not moved:
                    unwind(folder, target)
                    if not folder.exists():
                        quietly(label_path(folder).unlink, missing_ok=True)
                done = saved + ([backup] if moved else [])
                failure = f"could not back up {str(relative)!a}: {error}"
                if not done:
                    raise Refused(failure) from error
                raise Partial(failure, f"{len(done)} of {len(sources)} approved files moved to private "
                                       f"backups ({', '.join(done)})",
                              "Check twiggle sensitive list before retrying.") from error
            saved.append(backup)
        return saved, protected


def entry(folder):
    """Each random backup directory must contain exactly one original relative path."""
    path = private(folder)
    while True:
        items = list(path.iterdir())
        if len(items) != 1:
            raise Refused(f"incomplete or modified backup {folder.name}; inspect private storage")
        path = items[0]
        if not stat.S_ISDIR(path.lstat().st_mode):
            break
    relative = str(path.relative_to(folder))
    validate([relative])
    info = regular(path)
    if info.st_mode & 0o077 or not unchanged(relative, info, folder.name.rpartition("-")[2]):
        raise Refused("private backup changed; inspect private storage")
    return {"id": folder.name, "file": relative, **read_label(folder), "bytes": info.st_size,
            "allocated_bytes": info.st_blocks * 512, "modified": int(info.st_mtime)}


def encrypted_copy(folder, record, recipient):
    """Stream one checked descriptor to GnuPG. Never overwrite or remove the original."""
    if not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", recipient):
        raise Refused("use the full verified GPG recipient fingerprint")
    relative = record["file"]
    with safepath.parent(folder, relative) as (directory, name), \
            safepath.open_file(directory, name, what="private backup") as (source, info):
        expected = folder.name.rsplit("-", 1)[1]
        if info.st_mode & 0o077 or not unchanged(relative, owned_regular(info), expected):
            raise Refused("private backup changed before export")
        fd, path = tempfile.mkstemp(prefix="export-", suffix=".gpg", dir=folder.parent.parent)
        try:
            with os.fdopen(fd, "wb") as output:
                # Trust only the exact fingerprint the owner supplied. No lookup
                # over the network, inherited extra recipients or gpg.conf hooks.
                result = subprocess.run(
                    ["gpg", "--no-options", "--batch", "--no-tty", "--no-auto-key-locate",
                     "--trust-model", "always", "--recipient", recipient, "--encrypt"],
                    cwd=folder.parent.parent, stdin=source, stdout=output, stderr=subprocess.DEVNULL,
                    timeout=120, check=False)
                if result.returncode or not output.tell() or not unchanged(relative, os.fstat(source), expected):
                    raise Refused("GPG export failed; verify the local encryption key and backup")
                os.fsync(output.fileno())
        except BaseException:
            quietly(os.unlink, path)
            raise
    return {"path": path, "plaintext_retained": True,
            "note": "Verify decryption before deleting the original with twiggle sensitive delete."}


def manage(reg, args):
    op = args.operation
    reading = op in ("show", "list") or (op == "prune" and not args.apply)
    with reg.locked(read_only=reading):
        if not reading and reg.root != reg.primary:
            raise Refused("manage sensitive files from the primary checkout")
        name, paths, copies = policy(reg)
        old = None if name else legacy(reg)
        if op in ("set", "add", "copy") or (op == "disable" and (paths or old)):
            requested = validate(args.paths) if op != "disable" else []
            if requested:
                check_approval(reg.primary, requested)
            for path in requested if op == "copy" else ():
                if not os.path.lexists(reg.primary / path):
                    raise Refused(f"no such file in the primary checkout: {path!a}")
            # A task may change its copy, so a copied path is always approved for backup too.
            paths = validate(list(set(paths).union(requested))) if op in ("add", "copy") else requested
            copies = sorted(set(copies).union(requested if op == "copy" else ()).intersection(paths))
            # Keep finding an older version's backups: its vault name only
            # chooses a folder inside the private backup storage.
            name = name or (old and old[0]) or secrets.token_hex(16)
            data = {"vault": name, "paths": paths, "copies": copies}
            if len(json.dumps(data, indent=2)) > LIMIT:
                raise Refused("sensitive file policy too large")
            if op in ("set", "add", "copy"):
                vault(reg, name, create=True)
            write_json(policy_file(reg), data)
            old = None
        if op != "show" and name and os.path.lexists(reg.home / POLICY):
            # Replaced by the private policy: it approves nothing. Retried until it succeeds.
            quietly((reg.home / POLICY).unlink, missing_ok=True)
        if op in ("show", "set", "add", "copy", "disable"):
            result = {"scope": "clone", "paths": paths, **({"copies": copies} if copies else {})}
            if old:
                result["previous_paths"] = old[1]
                result["note"] = ("an older Twiggle version kept this list in the shared Git folder, where "
                                  "agents can change it, so it is not used. Review it, then run "
                                  "twiggle sensitive set with the paths to keep (or disable).")
            return result
        # Backups an older version made stay listable, restorable and deletable.
        name = name or (old and old[0])
        if op == "prune":
            return prune(vault(reg, name) if name else None, args.older_than, args.apply)
        if op == "list":
            entries, review, leftovers = [], [], []
            for folder in sorted(vault(reg, name).iterdir()) if name else ():
                if BACKUP.fullmatch(folder.name):
                    try:
                        entries.append(entry(folder))
                    except (OSError, Refused):
                        (leftovers if holds_nothing(folder) else review).append(folder.name)
                    label = label_path(folder)
                    if os.path.lexists(label) and parse_label(label) is None:
                        review.append(label.name)  # Not a label Twiggle wrote: never trusted or removed.
                elif orphan_label(folder):
                    (leftovers if parse_label(folder) is not None else review).append(folder.name)
            report = {"backups": entries, "review": review, "bytes": sum(e["bytes"] for e in entries),
                      "allocated_bytes": sum(e["allocated_bytes"] for e in entries)}
            if leftovers:
                report["leftovers"] = leftovers  # Empty folders and orphan labels; removed on the next restore or delete.
            return report
        if not name or not BACKUP.fullmatch(args.id):
            raise Refused("use an exact ID from twiggle sensitive list")
        if op == "delete" and args.confirm != args.id:
            raise Refused("repeat the exact backup ID after --confirm")  # Before anything changes.
        folder = vault(reg, name) / args.id
        record = entry(folder)
        if op == "export":
            try:
                return encrypted_copy(folder, record, args.recipient)
            except subprocess.TimeoutExpired as error:
                raise Refused("GPG export timed out; original retained") from error
        if op == "restore":
            destination = Path(tempfile.mkdtemp(prefix="recovered-", dir=folder.parent.parent)) / "files"
            folder.rename(destination)
            # Restored: from here on, report that, whatever the tidying below meets.
            result = {"restored": args.id, **{k: record[k] for k in ("branch", "workspace") if k in record},
                      "path": str(destination / record["file"])}
            return tidy(result, folder, labels=[label_path(folder)])
        if op == "delete":
            return discard(folder, record)
        raise Refused("unknown sensitive file operation")


def discard(folder, record):
    """Delete one backup that `entry` just verified, then tidy after it."""
    target = folder / record["file"]
    target.unlink()
    # Deleted: from here on, report that, whatever the tidying below meets.
    folders = []
    for parent in target.parents:
        folders.append(parent)
        if parent == folder:
            break
    return tidy({"deleted": folder.name}, folder, folders=folders, labels=[label_path(folder)])


def prune(store, days, apply):
    """Backups released more than `days` days ago, deleted only with `apply`.
    Only a verified backup with a label Twiggle wrote has a release time:
    older backups, and anything in review, are never pruned."""
    cutoff = time.time() - days * 86400
    chosen, kept = [], 0
    for folder in sorted(store.iterdir()) if store else ():
        if not BACKUP.fullmatch(folder.name):
            continue
        try:
            record = entry(folder)
        except (OSError, Refused):
            continue  # Listed under review by sensitive list; never pruned.
        if "released" in record and record["released"] < cutoff:
            chosen.append((folder, record))
        else:
            kept += 1
    report = {"dry_run": not apply, "older_than_days": days, "kept": kept,
              "bytes": sum(record["bytes"] for _, record in chosen)}
    if not apply:
        report["backups"] = [{k: record[k] for k in ("id", "file", "branch", "released") if k in record}
                             for _, record in chosen]
        return report
    report["deleted"], report["skipped"], warnings = [], [], []
    for folder, _ in chosen:
        try:
            record = entry(folder)  # Again, just before deleting it, with its label.
            if "released" not in record or record["released"] >= cutoff:
                raise Refused("its release record changed or is missing; kept")
            result = discard(folder, record)
        except (OSError, Refused) as error:
            report["skipped"].append({"id": folder.name, "reason": str(error)})
            continue
        report["deleted"].append(folder.name)
        if "cleanup_warning" in result:
            warnings.append(result["cleanup_warning"])
    if warnings:
        report["cleanup_warning"] = warnings[-1]
    return report


def holds_nothing(folder):
    """True only for a backup folder proven to hold nothing but empty folders:
    what an interrupted cleanup leaves after its file was restored or deleted.
    The folder itself is checked before it is read, and anything uncertain
    (a link, a foreign owner, a folder that cannot be read) counts as not
    empty, so it stays in review."""
    try:
        private(folder)  # A real owner-only folder, not a link: checked without following it.
    except (OSError, Refused):
        return False

    def fail(error):
        raise error

    try:
        for parent, folders, files in os.walk(folder, onerror=fail, followlinks=False):
            if files:
                return False
            for name in folders:
                info = os.lstat(os.path.join(parent, name))
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
                    return False
    except OSError:
        return False
    return True


def orphan_label(path):
    """A label whose backup folder is gone."""
    return path.suffix == ".json" and bool(BACKUP.fullmatch(path.stem)) and not os.path.lexists(path.with_suffix(""))


def clear_leftovers(store, keep, cleanup):
    """Remove other backups' proven-empty folders and orphan labels Twiggle
    wrote. Anything else stays for review; failures go to `cleanup`."""
    try:
        paths = list(store.iterdir())
    except OSError as error:
        cleanup.keep("other leftovers", f"could not list private storage: {error.strerror or error}")
        return
    for path in paths:
        if path.name in (keep, keep + ".json"):
            continue
        if BACKUP.fullmatch(path.name) and holds_nothing(path):
            for parent, _, _ in sorted(os.walk(path, followlinks=False), key=lambda w: -len(w[0])):
                cleanup.attempt(os.path.relpath(parent, store), os.rmdir, parent)  # Only ever empty.
            path = label_path(path)
        if orphan_label(path) and parse_label(path) is not None:
            cleanup.attempt(path.name, path.unlink, missing_ok=True)


def tidy(result, folder, folders=(), labels=()):
    """After a restore or delete: remove the backup's empty folders and label,
    then other backups' leftovers. Failures never hide the completed restore
    or deletion: they are named in cleanup_warning."""
    cleanup = Cleanup()
    for path in folders:
        cleanup.attempt(path.name, path.rmdir)
    for label in labels:
        if parse_label(label) is None and os.path.lexists(label):
            cleanup.keep(label.name, "not a label Twiggle wrote; kept for review")
        else:
            cleanup.attempt(label.name, label.unlink, missing_ok=True)
    clear_leftovers(folder.parent, folder.name, cleanup)
    return cleanup.report(result, "None of them is a backup file. The next sensitive restore or delete "
                                  "tries again; until then sensitive list shows them under leftovers or review.")
