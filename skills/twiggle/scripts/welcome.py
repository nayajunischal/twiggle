"""An inline command picker and its non-interactive shell guide."""

import os
import select
import shutil
import sys
import termios
import tty
import unicodedata

import integration
from discovery import Refused
from policy import LIVE_MAX
from registry import Registry

TEAL, GREEN = 30, 29
# Three rows of Unicode Braille dots, using the terminal's own foreground.
SMALL_SPRIG = (
    "⢀⠤⣠⠞⠙⠦⠤⣤⣄",
    "⠘⡆ ⠊⠁⠢⢤⣪⠇",
    " ⠙⠦⠤⠖⠚⠉",
)
MARK_WIDTH = max(map(len, SMALL_SPRIG)) + 2
COMMANDS = {
    "ui": "Open the dashboard",
    "settings": "Adjust workspace and live limits",
    "cd": "Go to a workspace",
    "path": "Print a workspace path",
    "setup": "Connect your coding agents",
    "setup --check": "Check agent connections",
    "enable": "Enable chat routing in this clone",
    "demo": "Try two tasks in a temporary repo",
    "doctor": "Run project diagnostics",
    "preflight": "Check task readiness",
    "status": "View worktrees and previews",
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
            live = sum(reg.held(reg.home / f"live-{i}.lock") for i in range(1, LIVE_MAX + 1))
            project = f"{reg.primary.name} / {branch}"
        summary = f"{count} worktree{'s' if count != 1 else ''}  ·  {reserved} reserved  ·  {live} live"
        return project, summary, integration.enabled(reg)
    except (Refused, OSError, ValueError, KeyError):
        return reg.root.name, "Summary unavailable. Try twiggle status.", None


def guide(commands, width):
    """Static output stays copyable, including when stdout is not UTF-8."""
    column = max(len(name) for name in commands) + 10
    hints = width >= column + max(len(COMMANDS[name]) for name in commands)
    for name in commands:
        command = f"twiggle {name}"
        print(f"  {command:<{column}}{COMMANDS[name]}" if hints else f"  {command}")


def keypress(fd):
    key = os.read(fd, 1)
    if (key == b"\x1b" and select.select([fd], [], [], 0.06)[0]
            and os.read(fd, 1) in (b"[", b"O") and select.select([fd], [], [], 0.06)[0]):
        return {b"A": b"k", b"B": b"j"}.get(os.read(fd, 1), b"?")
    return key


def choose(commands, size, rail, marker, bold, reset):
    """Redraw only the options and footer. Leave the shell and its history in place."""
    fd = sys.stdin.fileno()
    original = termios.tcgetattr(fd)
    index = 0
    column = max(len(COMMANDS[name]) for name in commands) + 4
    show_commands = size.columns > column + 13 + max(map(len, commands))
    hint = "↑↓ Move   Enter Select   Esc Cancel" if size.columns >= 40 else "↑↓ Move  ↵ Run  Esc Back"
    up = f"\r\033[{len(commands) + 1}A"
    try:
        tty.setcbreak(fd, termios.TCSANOW)
        while True:
            rows = []
            for i, name in enumerate(commands):
                label = fit(COMMANDS[name], size.columns - 6)
                text = f"{label:<{column}}twiggle {name}" if show_commands else label
                option = f"{marker} {bold}{text}{reset}" if i == index else f"□ {text}"
                rows.append(f"{rail}  {option}")
            print("\n".join([*rows, rail, f"└  {hint}"]), end="", flush=True)
            key = keypress(fd)
            while key not in (b"", b"\x04", b"\x1b", b"q", b"Q", b"\r", b"\n", b"j", b"k", b"\t"):
                key = keypress(fd)
            if shutil.get_terminal_size() != size:
                # A reflow can move the cursor outside the menu. Never erase earlier output.
                print("\nTerminal resized. Run twiggle again.")
                return None
            if key not in (b"j", b"k", b"\t"):
                selected = commands[index] if key in (b"\r", b"\n") else None
                print(up + "\033[A\033[J" + ("└  twiggle " + selected if selected else "└  Cancelled"))
                return selected
            index = (index + (-1 if key == b"k" else 1)) % len(commands)
            print(up, end="")
    finally:
        # Only input flags changed. Restoring them needn't wait for the PTY reader.
        termios.tcsetattr(fd, termios.TCSANOW, original)


def show(directory=".", *, prompt=False):
    size = shutil.get_terminal_size()
    width = max(1, size.columns - 4)
    if not interactive():
        print("Twiggle  -  Git worktrees for parallel agents\n")
        guide(("demo", "setup", "ui", "--help"), width)
        return None

    # Only color graphic marks. Text inherits the user's foreground on both light and dark themes.
    rail, diamond, marker = "│", "◆", "■"
    bold = reset = ""
    if not os.getenv("NO_COLOR"):
        bold, reset = "\033[1m", "\033[0m"
        if "256color" in os.environ["TERM"]:
            rail = f"\033[38;5;{TEAL}m│{reset}"
            diamond = f"\033[38;5;{TEAL}m◆{reset}"
            marker = f"\033[38;5;{GREEN}m■{reset}"

    info = overview(directory)
    project = ""
    if info:
        name, summary, enabled = info
        project = ("  ·  " if cells(name) + 12 <= width else f"\n{rail}  ") + fit(name, width)
        routing = "" if enabled is None else "  ·  chat routing " + ("on" if enabled else "off")
        if len(summary + routing) <= width:
            summary += routing
        elif len(summary) > width:
            summary = summary.replace("  ·  ", "  ")
        commands = ("status", "preflight", "doctor", "setup --check", "ui", "cd", "settings", "--help")
    else:
        summary = "Git worktrees for parallel agents"
        commands = ("demo", "setup --check", "ui", "--help")
    # Keep the same three header lines and never wrap a project to fit the logo.
    title = f"{bold}Twiggle{reset}{project}"
    footer = rail
    if prompt and "\n" not in project and max(len("Twiggle") + cells(project), cells(summary)) + MARK_WIDTH <= width:
        title = SMALL_SPRIG[0].ljust(MARK_WIDTH) + title
        summary = SMALL_SPRIG[1].ljust(MARK_WIDTH) + summary
        footer += "  " + SMALL_SPRIG[2]
    print(f"┌  {title}\n{rail}  {fit(summary, width)}\n{footer}")
    if not prompt or size.columns < 28 or size.lines < len(commands) + 8:
        print("└  Commands")
        if info:
            guide(("status", "ui", "enable" if enabled is False else "doctor", "--help"), width)
        else:
            guide(("demo", "setup", "ui", "--help"), width)
        return None

    print(f"{diamond}  {bold}{fit('What would you like to do?', width)}{reset}")
    return choose(commands, size, rail, marker, bold, reset)
