"""Allocation hints for independently prepared parts of a mixed checkout."""

import argparse
import os
from pathlib import Path

import python_env
from discovery import (
    COMPONENTS,
    Refused,
    affects,
    kind_of,
    place,
    scope_of,
    valid_scope,
)
from policy import npm_context


def component(text):
    kind, separator, directory = text.partition(":")
    if kind not in COMPONENTS or (separator and not valid_scope(directory)):
        raise argparse.ArgumentTypeError("expected node or python, optionally followed by :relative/path")
    return text


def needs(text):
    return sorted({component(part) for part in text.split(",")})


def contexts(env):
    # Do not start interpreters, package managers or project scripts during allocation.
    exact, checks = python_env.context(env)
    return {"node": npm_context(), "python": exact, "python_context": checks,
            "python_legacy": python_env.tools(env, device=True)}


def dependency_path(path, part):
    kind, _, scope = part.partition(":")
    directory = path / scope / COMPONENTS[kind]
    try:
        if directory.resolve() == directory and not (kind == "python" and (directory / "pyvenv.cfg").is_symlink()):
            return directory
    except (OSError, RuntimeError):
        pass
    raise Refused(f"cannot verify an unlinked dependency path for {part}")


def identity(path, part, like=None):
    """`like` is a saved identity to compare with, if any."""
    try:
        directory = dependency_path(path, part)
        if not directory.is_dir():
            return None
        if part.partition(":")[0] == "python" and not (directory / "pyvenv.cfg").is_file():
            return None
        return place(directory.stat(), like)
    except (OSError, Refused):
        return None


def modified(profile, part):
    edits = profile.get("modified_inputs", ())
    return any(affects(part, name) for name in edits) if part else bool(edits)


class Altered(Refused):
    """Dependencies in an idle slot are no longer what setup left there."""

    def __init__(self, parts):
        super().__init__("dependencies changed since setup: " + ", ".join(parts))
        self.parts = parts


def managed(slot, key, mark):
    """Node setups that `deps` or `sync` stamp and verify themselves."""
    return bool(mark.get("sync_tree") or (key == "node" and slot.get("npm_key")))


def contents(slot, key, like=None):
    from snapshots import contents_stamp  # Only setup and reuse need it.

    return contents_stamp(dependency_path(Path(slot["path"]), key), like)


def altered(slot):
    """Node setups recorded by `run --prepare` whose contents changed since."""
    parts = []
    for key, mark in slot.get("components", {}).items():
        if key.partition(":")[0] != "node" or managed(slot, key, mark) or mark.get("altered") or not mark.get("tree"):
            continue
        if identity(Path(slot["path"]), key, mark["directory"]) != mark["directory"]:
            continue  # assess() already reports a missing or replaced folder.
        try:
            same = contents(slot, key, mark["tree"]) == mark["tree"]
        except (OSError, Refused):
            same = False
        if not same:
            parts.append(key)
    return parts


def without(slot, parts):
    """The slot with these setups marked as changed, so nothing counts them as
    prepared until setup runs again. The files stay where they are."""
    marks = {key: {**mark, "altered": True} if key in parts else mark for key, mark in slot["components"].items()}
    return {**{key: value for key, value in slot.items() if key != "prepared"}, "components": marks}


def record(slot, profile, part=None, *, env=os.environ, sync=None):
    """Only called after a successful setup, under the workspace command lock."""
    fingerprints = profile["component_fingerprints"]
    context = contexts(env)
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
        if sync:
            mark.update(sync)
        if kind == "node" and not managed(slot, key, mark):
            try:
                mark["tree"] = contents(slot, key)
            except (OSError, Refused):
                if part:
                    raise Refused(f"cannot record node_modules after {key} setup") from None
                continue
        if kind == "python":
            snapshot = python_env.snapshot(dependency_path(Path(slot["path"]), key))
            if not snapshot:
                if part:
                    raise Refused(f"cannot verify the interpreter and site-packages after {key} setup")
                continue
            try:
                tree = python_env.tree_stamp(dependency_path(Path(slot["path"]), key))
            except (OSError, Refused):
                if part:
                    raise Refused(f"cannot record the Python environment after {key} setup") from None
                continue
            # Compared before the checkout is handed to another task (twiggle.reusable).
            mark.update(venv=snapshot, python_context=context["python_context"], tree=tree)
        # A prewarm journal can still reference the previous marks.
        slot["components"] = {**slot.get("components", {}), key: mark}


def assess(slot, profile, context):
    """Explain the first mismatch without exposing configuration values or file names."""
    reasons, checks = {}, {}
    for key, mark in slot.get("components", {}).items():
        kind, _, scope = key.partition(":")
        if profile["component_fingerprints"].get(key) != mark["fingerprint"] or modified(profile, key):
            reasons[key] = "inputs changed"
        elif identity(Path(slot["path"]), key, mark["directory"]) != mark["directory"]:
            reasons[key] = "dependency directory missing or changed"
        elif kind == "python":
            directory = Path(slot["path"]) / scope / COMPONENTS[kind]
            reason, checks[key] = python_env.check(directory, mark, context)
            if reason:
                reasons[key] = reason
            elif not mark.get("tree"):
                # Recorded before contents were stamped: nothing to compare
                # before reuse, so it never counts until setup or adopt records one.
                reasons[key] = "Python environment contents unrecorded"
        elif mark.get("altered"):
            reasons[key] = "dependencies changed since setup"
        elif not mark.get("tree") and not managed(slot, key, mark):
            # Recorded before contents were stamped, as for Python above.
            reasons[key] = "Node dependency contents unrecorded"
        elif context[kind] != mark["context"]:
            reasons[key] = "tool context changed"
    return reasons, checks


def prepared(slot, profile, invalid):
    return not invalid and not profile.get("modified_inputs") and slot.get("prepared") == profile["fingerprint"]


def roots(profile):
    """Don't double-count synthetic repository-wide keys for nested-only installs."""
    keys = profile["component_fingerprints"]
    nested = {k.partition(":")[0] for k in keys if ":" in k}
    top = {kind_of(path) for path in profile["inputs"] if not scope_of(path)}
    return {k for k in keys if k not in nested or k in top}


def evidence(slot, profile, context, keys):
    """Separate a project's setup stamp from individual component evidence."""
    marks = slot.get("components", {})
    invalid, checks = assess(slot, profile, context)
    matches = marks.keys() - invalid.keys()
    project = prepared(slot, profile, invalid)
    states = {}
    for key in sorted(keys):
        if key in matches:
            state = "matched"
        elif invalid.get(key) == "tool context changed":
            state = "revalidation_required"
        elif key in invalid:
            state = "stale"
        elif project or (slot and identity(Path(slot["path"]), key)):
            state = "unrecorded"
        else:
            state = "missing"
        states[key] = state
    return {"components": states, "matching_components": sorted(matches),
            "invalidated": invalid, "python_checks": checks, "preparation_matches": project}


def report(slot, profile, env):
    requested = slot.get("needs", [])
    keys = roots(profile).union(requested, slot.get("components", {}))
    return {"requested_components": requested,
            **evidence(slot, profile, contexts(env) if slot.get("components") else None, keys)}
