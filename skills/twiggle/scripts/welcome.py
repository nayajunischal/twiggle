"""One shell-friendly overview. Only the explicit dashboard reads keys."""

import os
import shutil
import sys
import unicodedata

import integration
from discovery import Refused
from orchestration import LIVE_LIMIT
from registry import Registry

# Two square pixels per cell, matching the fork in assets/twiggle.svg.
FORK = ("███   ███", "▀█▀   ▀█▀", " ▀▀▀█▀▀▀", "   ███")
GOLD, ORANGE = 221, 209
COMMANDS = {
    "ui": "Open the dashboard",
    "setup": "Connect your coding agents",
    "enable": "Enable chat routing in this clone",
    "demo": "Try two tasks in a temporary repo",
    "doctor": "Check your project setup",
    "preflight": "Check setup and preview readiness",
    "status": "List worktrees and previews",
    "current": "Find this chat's reservation",
    "recover": "Return a closed chat's clean workspace",
    "--help": "List all commands",
}


def clean(text):
    # A checkout path can contain terminal controls, line breaks and surrogate escapes.
    return "".join(c if c.isprintable() else "?" for c in str(text))


def cells(text):
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1
               for c in text)


def fit(text, width):
    text = clean(text)
    if cells(text) <= width:
        return text
    end = 0
    for char in text:
        width -= cells(char)
        if width < 1:
            break
        end += 1
    return text[:end] + "…"


def interactive():
    return (sys.stdin.isatty() and sys.stdout.isatty() and os.getenv("TERM", "") not in ("", "dumb")
            and not os.getenv("CI") and not os.getenv("TWIGGLE_PLAIN")
            and (sys.stdout.encoding or "").lower() in ("utf-8", "utf8"))


def overview(directory):
    """Count registrations and held permits without scanning processes or checkout contents."""
    try:
        reg = Registry(directory)
    except (Refused, OSError):
        return None
    try:
        with reg.locked(read_only=True, blocking=False):
            tree = reg.trees[str(reg.root)]
            branch = (tree.get("branch") or "detached").removeprefix("refs/heads/")
            count = len(reg.trees)
            reserved = sum(bool(slot.get("lease")) for slot in reg.slots.values())
            live = sum(reg.held(reg.home / f"live-{i}.lock") for i in range(1, LIVE_LIMIT + 1))
            project = f"{reg.primary.name} / {branch}"
        summary = f"{count} worktree{'s' if count != 1 else ''}   {reserved} reserved   {live} live"
        return project, summary, integration.enabled(reg)
    except (Refused, OSError, ValueError, KeyError):
        return reg.root.name, "Summary unavailable. Try twiggle status.", None


def show(directory="."):
    terminal = interactive()
    width = max(1, shutil.get_terminal_size().columns - 2)
    bold = muted = gold = orange = reset = ""
    if terminal and not os.getenv("NO_COLOR"):
        bold, muted, reset = "\033[1m", "\033[2m", "\033[0m"
        if "256color" in os.environ["TERM"]:
            gold, orange = f"\033[38;5;{GOLD}m", f"\033[38;5;{ORANGE}m"
        else:
            gold, orange = "\033[93m", "\033[33m"

    # Keep project information out of pipes, logs and the static guide.
    info = overview(directory) if terminal else None
    commands = ("demo", "setup", "ui", "--help")
    mark = terminal and width >= 55
    space = width - 12 if mark else width
    title = f"{bold}twiggle{reset}"
    tagline = "Git worktrees for parallel agents"
    if space >= len(tagline) + 10:
        title += f"   {muted}{tagline}{reset}"
    lines = [title]
    if info:
        project, summary, enabled = info
        commands = ("status", "ui", "enable" if enabled is False else "doctor", "--help")
        routing = "" if enabled is None else "   chat routing " + ("on" if enabled else "off")
        if space < len(routing) + cells(project):
            routing = ""
        lines += ["", f"{bold}{fit(project, space - len(routing))}{reset}{muted}{routing}{reset}",
                  fit(summary, space)]
    elif mark:
        lines += ["", "Run twiggle in a Git checkout", "to see your worktrees here."]

    print()
    for i, line in enumerate(lines):
        prefix = f"{gold if i < 2 else orange}{FORK[i]:9}{reset}   " if mark else ""
        print(f"  {prefix}{line}".rstrip())
    print()
    hints = width >= 17 + max(len(COMMANDS[name]) for name in commands)
    for name in commands:
        command = f"twiggle {name}"
        if hints:
            print(f"  {gold}{command:<17}{reset}{COMMANDS[name]}")
        else:
            print(f"  {gold}{command}{reset}")
    print()
