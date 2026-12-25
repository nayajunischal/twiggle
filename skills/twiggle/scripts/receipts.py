"""Readable receipts for a person at a terminal. Everything else gets JSON.

Scripts read a pipe, and agent chats identify themselves in the environment,
so neither ever sees this text."""

import sys

from discovery import say
from integration import SESSION_VARS, session_value


def readable(args):
    return (getattr(args, "json", None) is False and not getattr(args, "explain", False) and sys.stdout.isatty()
            and not any(session_value(name) for name in (*SESSION_VARS.values(), "TWIGGLE_SESSION")))


def show(action, result):
    if action in ("enable", "disable"):
        say(f"Twiggle is {'on' if result['enabled'] else 'off'} for {result['root']}")
        if result["enabled"]:
            say("Open a new chat there to use it.")
    elif action == "work":
        reserved(result)
    else:
        returned(result)


def row(label, text):
    say(f"  {label:<8} {text}")


def reserved(result):
    say(f"Reserved {result['branch']} in a {'reused' if result['action'] == 'reused' else 'new'} workspace")
    row("Folder", result["path"])
    row("Base", f"{result['base_ref'] or 'HEAD'} ({result['base'][:10]})")
    if result.get("base_note"):
        row("Note", result["base_note"])
    states = result.get("components", {})
    invalid = result.get("invalidated", {})
    if states:
        row("Setup", ", ".join(f"{key} ready" if state == "matched" else
                               f"{key} needs setup ({invalid.get(key, state)})" for key, state in states.items()))
    row("Lease", f"{result['lease']} (keep it private)")
    say(f"When you're done: twiggle release {result['lease']}")


def returned(result):
    names = {"released": "Released", "restored": "Released", "recovered": "Recovered"}
    say(f"{names.get(result['action'], result['action'])} {result.get('branch') or result['id']}")
    if result.get("commit"):
        kept = "Your checkout is back on its earlier branch." if result["action"] == "restored" else (
            "The workspace is free for another task.")
        say(f"The branch is kept at {result['commit'][:10]}. {kept}")
    if result.get("workspace"):
        row("State", result["workspace"])
    if result.get("path"):
        row("Folder", result["path"])
    if result.get("output_archive"):
        row("Outputs", result["output_archive"])
    if result.get("sensitive_backups"):
        row("Backups", f"{', '.join(result['sensitive_backups'])} (see twiggle sensitive list)")
    cleanup = result.get("cleanup") or {}
    for item in cleanup.get("removed", ()):
        row("Cleaned", f"idle workspace {item['id'] if isinstance(item, dict) else item}")
    for name in ("output_archive_warning", "warning", "cleanup_warning"):
        if result.get(name):
            row("Warning", result[name])
    if result.get("next"):
        say(result["next"])
