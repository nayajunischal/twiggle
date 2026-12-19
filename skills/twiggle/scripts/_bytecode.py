"""Point Python's bytecode cache at a private folder.

The CLI runs with -B, which keeps the skill tree free of __pycache__ folders but
would recompile the whole CLI on every short-lived command. Importing this
module first moves the cache somewhere private instead, so the modules imported
after it are cached there. It must be imported before any other Twiggle module.
CACHE is the folder in use, or None when Python's default applies.
"""

import os
import sys
from pathlib import Path


def configure():
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    cache = base / "twiggle" / f"pycache-{sys.version_info[0]}.{sys.version_info[1]}"
    try:
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = cache.lstat()
    except OSError:
        return None
    # Never load bytecode another account could have written.
    if cache.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return None
    # Python skips writes it cannot make without a word, so only report a
    # folder its owner can search and write, on a writable filesystem.
    if info.st_mode & 0o300 != 0o300 or not os.access(cache, os.W_OK | os.X_OK):
        return None
    sys.pycache_prefix = str(cache)
    sys.dont_write_bytecode = False
    return str(cache)


CACHE = configure()
