"""Per-clone state kept outside every checkout and its shared .git folder.

Agents edit files in their checkout and, through Git, in the shared Git
folder, so anything Twiggle must trust later (the MCP key, the npm snapshot,
the approved sensitive file list) lives under the user's state folder instead,
owner-only. This scopes what a sandboxed agent can reach; it is not a
boundary against code running freely as the same user.
"""

import hashlib
import os
import stat
from pathlib import Path


class UnsafeFolder(Exception):
    pass


def state_home():
    state = os.getenv("XDG_STATE_HOME")
    base = Path(state) if state and os.path.isabs(state) else Path.home() / ".local/state"
    return base / "twiggle"


def clone_id(common):
    """Stable for one clone however its Git folder is spelled."""
    return hashlib.sha256(os.fsencode(os.path.realpath(common))).hexdigest()[:32]


def private_folder(folder):
    """Create `folder` and every folder from the Twiggle state home down to
    it owner-only. A link, a folder owned by someone else or one others can
    open is refused, never repaired."""
    top = state_home()
    chain = [top, *(top / part for part in _parts(folder.relative_to(top)))]
    top.parent.mkdir(parents=True, exist_ok=True)
    for directory in chain:
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            pass
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise UnsafeFolder(str(directory))
    return folder


def _parts(relative):
    built = Path()
    for part in relative.parts:
        built = built / part
        yield built
