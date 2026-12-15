"""Allocation hints for independently prepared parts of a mixed checkout."""

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path

from discovery import COMPONENTS, Refused, kind_of
from policy import npm_context


def needs(text):
    parts = set(text.split(","))
    if not parts.issubset(COMPONENTS):
        raise argparse.ArgumentTypeError("expected node, python or node,python")
    return sorted(parts)


def contexts():
    # Do not start interpreters, package managers or project scripts during allocation.
    python = {k: v for k, v in os.environ.items()
              if k.startswith(("UV_", "PYTHON", "PIP_", "PYENV_")) or k in ("HOME", "VIRTUAL_ENV")}
    for tool in ("python3", "uv"):
        python[tool] = os.path.realpath(shutil.which(tool) or os.devnull)
    digest = hashlib.sha256(json.dumps(python, sort_keys=True).encode()).hexdigest()
    return {"node": npm_context(), "python": digest}


def identity(path, kind):
    directory = path / COMPONENTS[kind]
    try:
        if directory.is_symlink() or not directory.is_dir():
            return None
        if kind == "python":
            config = directory / "pyvenv.cfg"
            if config.is_symlink() or not config.is_file():
                return None
        stat = directory.stat()
        return [stat.st_dev, stat.st_ino]
    except OSError:
        return None


def record(slot, profile, part=None):
    """Only called after a successful setup, under the workspace command lock."""
    fingerprints = profile["component_fingerprints"]
    context = contexts()
    for kind in ([part] if part else fingerprints):
        directory = identity(Path(slot["path"]), kind)
        if not directory:
            if part:
                raise Refused(f"cannot verify a local {COMPONENTS[kind]} after {kind} setup")
            continue
        mark = {
            "fingerprint": fingerprints[kind], "context": context[kind], "directory": directory,
        }
        # A prewarm journal can still reference the previous marks.
        slot["components"] = {**slot.get("components", {}), kind: mark}


def matching(slot, profile, context):
    modified = {kind_of(name) for name in profile.get("modified_inputs", ())}
    return {kind for kind, mark in slot.get("components", {}).items()
            if kind in COMPONENTS and kind not in modified and "toolchain" not in modified
            and profile["component_fingerprints"].get(kind) == mark["fingerprint"]
            and context[kind] == mark["context"]
            and identity(Path(slot["path"]), kind) == mark["directory"]}


def report(slot, profile):
    matches = matching(slot, profile, contexts()) if slot.get("components") else set()
    return {
        "requested_components": slot.get("needs", []),
        "matching_components": sorted(matches),
        "preparation_matches": (not profile["modified_inputs"] and slot.get("prepared") == profile["fingerprint"]
                                and len(matches) == len(slot.get("components", {}))),
    }
