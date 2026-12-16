"""Clone-local approval to omit specific inherited settings from Twiggle commands."""

import json
import os
import stat

from discovery import Refused
from registry import write_json

ALLOWED = ("PYTHONPATH", "PYENV_ROOT")
FILE = "python-unset.json"
LIMIT = 256


def validate(names):
    if (not isinstance(names, list) or not 1 <= len(names) <= len(ALLOWED)
            or any(name not in ALLOWED for name in names) or len(set(names)) != len(names)):
        raise Refused("Python alignment accepts PYTHONPATH and/or PYENV_ROOT once each, without values")
    return [name for name in ALLOWED if name in names]


def load(reg):
    """Read one bounded, names-only snapshot. Only an absent file means no policy."""
    try:
        fd = os.open(reg.home / FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
                raise Refused("unsafe Python alignment file")
            data = stream.read(LIMIT + 1)
        if len(data) != info.st_size:
            raise Refused("Python alignment changed while reading")
        return validate(json.loads(data))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError) as error:
        raise Refused("unreadable Python alignment file") from error


def snapshot(reg):
    """Use this same mapping for Python evidence and the actual child."""
    unset = load(reg)
    env = os.environ.copy()
    for name in unset:
        env.pop(name, None)
    return unset, env


def manage(reg, args):
    if args.operation == "show":
        return {"scope": "clone", "unset": load(reg)}
    requested = validate(args.names) if args.operation == "set" else []
    with reg.locked():
        if reg.root != reg.primary:
            raise Refused("change Python alignment from the primary checkout")
        current = load(reg)
        if current != requested:
            if any(slot.get("lease") or slot.get("pending") for slot in reg.slots.values()):
                raise Refused("change Python alignment only when all workspaces are idle")
            if requested:
                write_json(reg.home / FILE, requested)
            else:
                (reg.home / FILE).unlink()
    return {"scope": "clone", "unset": requested}
