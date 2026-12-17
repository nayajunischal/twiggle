"""Opt-in, rename-only custody of individually ignored environment files."""

import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
from pathlib import Path

from discovery import CACHES, Refused, valid_scope
from registry import write_json

POLICY = "sensitive.json"
LIMIT = 16384
BACKUP = re.compile(r"[0-9a-f]{12}-[0-9a-f]{16}-[0-9a-f]{16}")


def validate(paths):
    if not isinstance(paths, list) or len(paths) > 64:
        raise Refused("expected up to 64 exact environment file paths")
    for name in paths:
        if (not isinstance(name, str) or not valid_scope(name)
                or not re.fullmatch(r"\.env(?:\.[A-Za-z0-9_-]+)*", Path(name).name)
                or set(Path(name).parts) & CACHES or any(c in name for c in "*?[]")):
            raise Refused("use exact relative paths such as .env or app/.env.local, outside caches")
    return sorted(set(paths))


def policy(reg):
    try:
        fd = os.open(reg.home / POLICY, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_size > LIMIT):
                raise Refused("unsafe sensitive file policy")
            data = json.loads(stream.read(LIMIT + 1))
    except FileNotFoundError:
        return None, []
    except (OSError, ValueError, RecursionError) as error:
        raise Refused("unreadable sensitive file policy") from error
    if (not isinstance(data, dict) or not isinstance(data.get("vault"), str)
            or not re.fullmatch(r"[a-f0-9]{32}", data["vault"])):
        raise Refused("invalid sensitive file policy")
    return data["vault"], validate(data.get("paths"))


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


def regular(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
        raise Refused("expected an owner-held regular environment file without links")
    return info


def stamp(relative, info):
    """Detect a replaced or edited backup without hashing its contents."""
    fields = [str(relative), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()[:16]


def secure(source, info):
    """Make an approved source owner-only before it moves, so a moved backup is
    always one `restore` accepts. Opens without following links and never reads."""
    if not info.st_mode & 0o077:
        return info
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_NOCTTY", 0))
    try:
        if not os.path.samestat(info, os.fstat(fd)):
            raise Refused("environment file changed before backup")
        os.fchmod(fd, 0o600)
        return os.fstat(fd)
    finally:
        os.close(fd)


def unwind(folder, target):
    """Remove only the empty directories this attempt created; never a payload."""
    for parent in target.parents:
        try:
            parent.rmdir()
        except OSError:
            return
        if parent == folder:
            return


def preserve(reg, root, files, head):
    """Recheck approval and all sources before moving any. Never read a payload.

    Files move one at a time. If one cannot move, the backups already made are
    named in the error, and nothing this attempt created stays behind empty."""
    with reg.locked():
        name, approved = policy(reg)
        for relative in files:
            if str(relative) not in approved:
                raise Refused("ignored files need review before reuse or removal; "
                              f"unapproved environment file: {str(relative)!a}")
        store = vault(reg, name)
        sources = {}
        for relative in files:
            source = root / relative
            if source.parent.resolve() != source.parent:
                raise Refused("linked environment file parent")
            info = regular(source)
            if info.st_dev != store.stat().st_dev:
                raise Refused("environment file and private storage must be on the same filesystem")
            sources[relative] = info
        for relative, info in sources.items():
            sources[relative] = secure(root / relative, info)  # Before any move: nothing to recover yet.
        saved = []
        for relative, info in sources.items():
            backup = f"{head[:12]}-{secrets.token_hex(8)}-{stamp(relative, info)}"
            folder = store / backup
            target = folder / relative
            moved = False
            try:
                folder.mkdir(mode=0o700)
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                source = root / relative
                if (source.parent.resolve() != source.parent
                        or stamp(relative, regular(source)) != stamp(relative, info)):
                    raise Refused("environment file changed before backup")
                source.rename(target)
                moved = True
                if not os.path.samestat(info, regular(target)) or regular(target).st_mode & 0o077:
                    raise Refused("environment file changed during backup; inspect private storage")
            except (OSError, Refused) as error:
                if not moved:
                    unwind(folder, target)
                done = saved + ([backup] if moved else [])
                note = (f"; {len(done)} of {len(sources)} approved files already moved to private "
                        f"backups ({', '.join(done)}). Check twiggle sensitive list before retrying"
                        if done else "")
                raise Refused(f"could not back up {str(relative)!a}: {error}{note}") from error
            saved.append(backup)
        return saved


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
    if info.st_mode & 0o077 or not folder.name.endswith("-" + stamp(relative, info)):
        raise Refused("private backup changed; inspect private storage")
    return {"id": folder.name, "file": relative, "bytes": info.st_size,
            "allocated_bytes": info.st_blocks * 512, "modified": int(info.st_mtime)}


def manage(reg, args):
    op = args.operation
    with reg.locked(read_only=op in ("show", "list")):
        if op not in ("show", "list") and reg.root != reg.primary:
            raise Refused("manage sensitive files from the primary checkout")
        name, paths = policy(reg)
        if op == "set" or (op == "disable" and paths):
            paths = validate(args.paths) if op == "set" else []
            name = name or secrets.token_hex(16)
            data = {"vault": name, "paths": paths}
            if len(json.dumps(data, indent=2)) > LIMIT:
                raise Refused("sensitive file policy too large")
            if op == "set":
                vault(reg, name, create=True)
            write_json(reg.home / POLICY, data)
        if op in ("show", "set", "disable"):
            return {"scope": "clone", "paths": paths}
        if op == "list":
            entries, review = [], []
            for folder in sorted(vault(reg, name).iterdir()) if name else ():
                if BACKUP.fullmatch(folder.name):
                    try:
                        entries.append(entry(folder))
                    except (OSError, Refused):
                        review.append(folder.name)
            return {"backups": entries, "review": review, "bytes": sum(e["bytes"] for e in entries),
                    "allocated_bytes": sum(e["allocated_bytes"] for e in entries)}
        if not name or not BACKUP.fullmatch(args.id):
            raise Refused("use an exact ID from twiggle sensitive list")
        folder = vault(reg, name) / args.id
        record = entry(folder)
        if op == "restore":
            destination = Path(tempfile.mkdtemp(prefix="recovered-", dir=folder.parent.parent)) / "files"
            folder.rename(destination)
            return {"restored": args.id, "path": str(destination / record["file"])}
        if op != "delete" or args.confirm != args.id:
            raise Refused("repeat the exact backup ID after --confirm")
        target = folder / record["file"]
        target.unlink()
        for parent in target.parents:
            parent.rmdir()
            if parent == folder:
                break
        return {"deleted": args.id}
