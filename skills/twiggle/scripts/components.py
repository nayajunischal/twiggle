"""Allocation hints for independently prepared parts of a mixed checkout."""

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path

from discovery import COMPONENTS, Refused, affects, valid_scope
from policy import npm_context


def component(text):
    kind, separator, directory = text.partition(":")
    if kind not in COMPONENTS or (separator and not valid_scope(directory)):
        raise argparse.ArgumentTypeError("expected node or python, optionally followed by :relative/path")
    return text


def needs(text):
    return sorted({component(part) for part in text.split(",")})


def contexts():
    # Do not start interpreters, package managers or project scripts during allocation.
    python = {k: v for k, v in os.environ.items()
              if k.startswith(("UV_", "PYTHON", "PIP_", "PYENV_")) or k in ("HOME", "VIRTUAL_ENV")}
    for tool in ("python3", "uv"):
        python[tool] = os.path.realpath(shutil.which(tool) or os.devnull)
    digest = hashlib.sha256(json.dumps(python, sort_keys=True).encode()).hexdigest()
    return {"node": npm_context(), "python": digest}


def dependency_path(path, part):
    kind, _, scope = part.partition(":")
    directory = path / scope / COMPONENTS[kind]
    try:
        if directory.resolve() == directory and not (kind == "python" and (directory / "pyvenv.cfg").is_symlink()):
            return directory
    except (OSError, RuntimeError):
        pass
    raise Refused(f"cannot verify an unlinked dependency path for {part}")


def identity(path, part):
    try:
        directory = dependency_path(path, part)
        if not directory.is_dir():
            return None
        if part.partition(":")[0] == "python" and not (directory / "pyvenv.cfg").is_file():
            return None
        stat = directory.stat()
        return [stat.st_dev, stat.st_ino]
    except (OSError, Refused):
        return None


def modified(profile, part):
    edits = profile.get("modified_inputs", ())
    return any(affects(part, name) for name in edits) if part else bool(edits)


def record(slot, profile, part=None):
    """Only called after a successful setup, under the workspace command lock."""
    fingerprints = profile["component_fingerprints"]
    context = contexts()
    for key in ([part] if part else fingerprints):
        kind = key.partition(":")[0]
        directory = identity(Path(slot["path"]), key)
        if not directory:
            if part:
                raise Refused(f"cannot verify a local {COMPONENTS[kind]} after {key} setup")
            continue
        mark = {
            "fingerprint": fingerprints[key], "context": context[kind], "directory": directory,
        }
        # A prewarm journal can still reference the previous marks.
        slot["components"] = {**slot.get("components", {}), key: mark}


def matching(slot, profile, context):
    return {key for key, mark in slot.get("components", {}).items()
            if key in profile["component_fingerprints"]
            and profile["component_fingerprints"][key] == mark["fingerprint"]
            and not modified(profile, key)
            and context[key.partition(":")[0]] == mark["context"]
            and identity(Path(slot["path"]), key) == mark["directory"]}


def report(slot, profile):
    matches = matching(slot, profile, contexts()) if slot.get("components") else set()
    return {
        "requested_components": slot.get("needs", []),
        "matching_components": sorted(matches),
        "preparation_matches": (not profile["modified_inputs"] and slot.get("prepared") == profile["fingerprint"]
                                and len(matches) == len(slot.get("components", {}))),
    }
