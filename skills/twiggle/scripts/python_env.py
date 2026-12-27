"""Read-only Python compatibility checks. Never run tools or load an environment."""

import hashlib
import os
import re
import shutil
import stat
from pathlib import Path

from discovery import STAMP, Refused, digest, place, with_device

# Everything outside this narrow list stays significant, including new settings.
SHELL = {"PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE", "PYTHON_COLORS",
         "PIP_DISABLE_PIP_VERSION_CHECK", "PIP_PROGRESS_BAR", "UV_NO_PROGRESS", "UV_COLOR"}
SHELL_GROUP = "output or bytecode settings"


def executable(path, device=False):
    """Include the resolved file, not just the name of a shim on PATH. `device`
    gives the form that older records have."""
    target = path.resolve(strict=True)
    info = target.stat()
    if not stat.S_ISREG(info.st_mode) or not os.access(target, os.X_OK):
        raise ValueError("not executable")
    fields = [info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    return digest([str(target), info.st_dev, *fields]) if device else STAMP + digest([str(target), *fields])


def tools(env, device=False):
    found = {}
    for tool in ("python3", "uv"):
        binary = shutil.which(tool, path=env.get("PATH"))
        try:
            found[tool] = executable(Path(binary), device) if binary else None
        except (OSError, RuntimeError, ValueError):
            found[tool] = "unreadable"
    return found


def context(env):
    settings = {k: v for k, v in env.items()
                if k.startswith(("UV_", "PYTHON", "PIP_", "PYENV_")) or k in ("HOME", "VIRTUAL_ENV")}
    groups = {"home": {}, "activation": {}, "Python settings": {}, "uv settings": {},
              "pip settings": {}, "pyenv settings": {}, SHELL_GROUP: {}}
    for key, value in settings.items():
        if key in SHELL:
            group = SHELL_GROUP
        elif key == "HOME":
            group = "home"
        elif key == "VIRTUAL_ENV":
            group = "activation"
        elif key.startswith("PYTHON"):
            group = "Python settings"
        else:
            group = key.partition("_")[0].lower() + " settings"
        groups[group][key] = value
    checks = {**{name: digest(values) for name, values in groups.items()}, **tools(env)}
    for tool in ("python3", "uv"):
        settings[tool] = os.path.realpath(shutil.which(tool, path=env.get("PATH")) or os.devnull)
    # Retain the old digest for older clients and for exact-only legacy records.
    return digest(settings), checks


def snapshot(directory, like=None):
    """Bounded config read plus file identities, including the venv's own
    interpreter, in the form of the saved snapshot it is compared with."""
    like = like or {}
    try:
        cfg = directory / "pyvenv.cfg"
        fd = os.open(cfg, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 65536:
                return None
            data = stream.read(65537)
        if len(data) != info.st_size:
            return None
        fields = {}
        for line in data.decode().splitlines():
            key, _, value = line.partition("=")
            fields[key.strip()] = value.strip()
        # stdlib venv writes version, uv and virtualenv write version_info.
        version = fields.get("version") or fields.get("version_info", "")
        match = re.match(r"^(3\.\d+)(?:\.|$)", version)
        if not match or not os.path.isabs(fields.get("home", "")) or (directory / "bin").is_symlink():
            return None
        packages = directory / "lib" / ("python" + match[1]) / "site-packages"
        if not packages.exists():
            packages = directory / "lib" / ("python" + match[1] + "t") / "site-packages"
        if packages.resolve(strict=True) != packages or not packages.is_dir():
            return None
        info = packages.stat()
        return {"configuration": hashlib.sha256(data).hexdigest(),
                "interpreter": executable(directory / "bin/python", with_device(like.get("interpreter"))),
                "site-packages": place(info, like.get("site-packages")),
                "isolated": fields.get("include-system-site-packages", "").lower() == "false"}
    except (OSError, RuntimeError, ValueError):
        return None


def tree_stamp(directory, like=None):
    """Every name, link target and file identity in an environment, so a
    reused one can be compared with what setup left. Change times cannot be
    set back. Python's own bytecode caches (`__pycache__`), which any run may
    write, are left out, and so are folder times, which only such caches
    change once every entry is counted.

    uv can hard-link files from a shared cache, and installing the same package
    in another project moves the change time of every such file. Those are held
    to their size and modification time, which an ordinary edit still moves.

    `like` is the saved stamp to compare with, whose form this one takes."""
    if directory.is_symlink() or not directory.is_dir():
        raise Refused("expected a real Python environment folder")
    stamp = hashlib.sha256()
    device = with_device(like)

    def walk(folder):
        with os.scandir(folder) as entries:
            for entry in sorted(entries, key=lambda item: item.name):
                if entry.name == "__pycache__":
                    continue
                info = entry.stat(follow_symlinks=False)
                stamp.update(os.fsencode(entry.name) + b"\0")
                if entry.is_dir(follow_symlinks=False):
                    stamp.update(repr((*([info.st_dev] if device else []), info.st_ino, info.st_mode)).encode() + b"\0")
                    walk(entry.path)
                    stamp.update(b"\0")
                    continue
                changed = None if info.st_nlink > 1 else info.st_ctime_ns
                identity = (*([info.st_dev] if device else []), info.st_ino, info.st_mode, info.st_size,
                            info.st_mtime_ns, changed)
                stamp.update(repr(identity).encode() + b"\0")
                if entry.is_symlink():
                    stamp.update(os.fsencode(os.readlink(entry.path)) + b"\0")

    walk(str(directory))
    return ("" if device else STAMP) + stamp.hexdigest()


def check(directory, mark, context):
    """Only unchanged artifacts plus an allowlisted shell difference can relax a miss."""
    current = snapshot(directory, mark.get("venv"))
    if not current:
        return "Python environment incomplete", {"status": "stale"}
    exact = mark["context"] == context["python"]
    if "venv" not in mark and "python_context" not in mark:
        # A legacy hash can't tell us which setting differed. Never infer one.
        if exact:
            return None, {"status": "legacy_exact"}
        return "tool context changed", {"status": "review", "changes": ["legacy context unavailable"]}
    saved = mark.get("venv", {})
    if saved != current:
        changes = [name for name in current if current[name] != saved.get(name)]
        return "Python environment changed", {"status": "stale", "changes": changes}

    before, now = mark.get("python_context", {}), context["python_context"]
    before = {name: now.get(name) if value and value == context.get("python_legacy", {}).get(name) else value
              for name, value in before.items()}
    changes = [name for name in now if before.get(name) != now[name]]
    if "unreadable" in now.values():
        return "tool context changed", {"status": "review", "changes": ["tool identity unavailable"]}
    if before == now and exact:
        return None, {"status": "exact"}
    if changes == [SHELL_GROUP] and before.keys() == now.keys() and not exact:
        if current["isolated"] and now["python3"]:
            return None, {"status": "revalidated", "changes": changes}
        return "tool context changed", {"status": "review", "changes": changes,
                                        "reason": "isolation or interpreter identity unverified"}
    return "tool context changed", {"status": "review", "changes": changes or ["unknown context"]}
