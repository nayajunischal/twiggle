"""Allocation hints for independently prepared parts of a mixed checkout."""

import argparse
from pathlib import Path

import python_env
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
    exact, checks = python_env.context()
    return {"node": npm_context(), "python": exact, "python_context": checks}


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
        if kind == "python":
            snapshot = python_env.snapshot(dependency_path(Path(slot["path"]), key))
            if not snapshot:
                if part:
                    raise Refused(f"cannot verify the interpreter and site-packages after {key} setup")
                continue
            mark.update(venv=snapshot, python_context=context["python_context"])
        # A prewarm journal can still reference the previous marks.
        slot["components"] = {**slot.get("components", {}), key: mark}


def assess(slot, profile, context):
    """Explain the first mismatch without exposing configuration values or file names."""
    reasons, checks = {}, {}
    for key, mark in slot.get("components", {}).items():
        kind, _, scope = key.partition(":")
        if profile["component_fingerprints"].get(key) != mark["fingerprint"] or modified(profile, key):
            reasons[key] = "inputs changed"
        elif identity(Path(slot["path"]), key) != mark["directory"]:
            reasons[key] = "dependency directory missing or changed"
        elif kind == "python":
            directory = Path(slot["path"]) / scope / COMPONENTS[kind]
            reason, checks[key] = python_env.check(directory, mark, context)
            if reason:
                reasons[key] = reason
        elif context[kind] != mark["context"]:
            reasons[key] = "tool context changed"
    return reasons, checks


def prepared(slot, profile, invalid):
    return not invalid and not profile.get("modified_inputs") and slot.get("prepared") == profile["fingerprint"]


def report(slot, profile):
    marks = slot.get("components", {})
    invalid, checks = assess(slot, profile, contexts() if marks else None)
    return {
        "requested_components": slot.get("needs", []),
        "python_checks": checks, "invalidated": invalid,
        "matching_components": sorted(marks.keys() - invalid.keys()),
        "preparation_matches": prepared(slot, profile, invalid),
    }
