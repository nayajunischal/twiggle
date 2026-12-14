"""Run a candidate patch in a disposable checkout with private warm npm dependencies."""

import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from discovery import Refused, git, kind_of, validate_checkout
from npm_deps import compatibility_key, setup_inputs, validate_project
from snapshots import copy_modules


@contextmanager
def patched_checkout(slot, info, patch):
    if slot.get("borrowed") or not slot.get("npm_key"):
        raise Refused("patch verification needs a managed checkout prepared by deps")
    path = Path(slot["path"])
    patch = Path(patch).resolve(strict=True)
    if not patch.is_file():
        raise Refused("provide a regular patch file")
    validate_checkout(path, info, pooled=True, verified_gitdir=slot["gitdir"])
    before = setup_inputs(path)
    validate_project(path, before)
    modules = path / "node_modules"
    if (compatibility_key(path, before["fingerprint"]) != slot["npm_key"]
            or modules.stat().st_ino != slot["npm_inode"]):
        raise Refused("dependency setup changed; revalidate before verification")

    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".verify-") as temp:
        scratch = Path(temp)
        # Separate refs and index. Share only the read-only Git object lookup.
        git(path, "clone", "-q", "--no-checkout", "--shared", "--template=", "--", str(path), temp)
        git(scratch, "remote", "remove", "origin")
        git(scratch, "-c", f"core.hooksPath={os.devnull}", "switch", "--detach", info["HEAD"])
        git(scratch, "apply", "--index", "--", str(patch))
        modified = git(scratch, "diff", "--cached", "--name-only", "--no-renames", "-z")
        if any(kind_of(name) or "node_modules" in Path(name).parts for name in modified.split("\0")):
            raise Refused("patch changes dependency inputs; use a separate lease and fresh setup")
        entries = git(scratch, "ls-files", "--stage", "-z").split("\0")
        if any(entry and not entry.startswith("100") for entry in entries):
            raise Refused("linked files and submodules require a separate lease")
        copy_modules(modules, scratch / "node_modules")
        yield scratch
