"""The no-argument greeting. No repository, subprocesses or graphics libraries needed."""

import os
import shutil
import sys
import time

# Two square pixels per terminal cell, matching assets/twiggle.svg.
SPROUT = (
    "       ▄████",
    "███▄  ▄██▀▀",
    " ▀▀▀▀██",
    " ▄████████▄",
    "███  ██  ███",
    "████████████",
    " ▀▀▀    ▀▀▀",
)
WORDMARK = (
    " ▄▄           ▄▄               ██",
    "▄██▄▄ ▄▄   ▄▄ ▄▄  ▄▄▄▄▄  ▄▄▄▄▄ ██  ▄▄▄▄",
    " ██   ██ ▄ ██ ██ ██  ██ ██  ██ ██ ██▄▄██",
    " ▀█▄▄ ▀██▀██▀ ██  ▀▀▀██  ▀▀▀██ ██ ▀█▄▄▄▄",
    "                  ▄▄▄█▀  ▄▄▄█▀",
    "",
    "Git worktrees for parallel agents",
)
COMMANDS = (
    ("twiggle ui", "Explore worktrees and live previews"),
    ("twiggle setup", "Connect your local coding agents"),
    ("twiggle enable", "Use Twiggle in chats in this clone"),
    ("twiggle demo", "Try Twiggle in a temporary repo"),
    ("twiggle doctor", "Check your setup"),
    ("twiggle preflight", "Preview setup and live blockers"),
    ("twiggle status", "Show worktrees and live previews"),
    ("twiggle current", "Find this chat's reservation"),
    ("twiggle recover", "Return a closed chat's clean workspace"),
    ("twiggle --help", "List all commands"),
)


def interactive():
    return (sys.stdin.isatty() and sys.stdout.isatty() and os.getenv("TERM", "") not in ("", "dumb")
            and not os.getenv("CI") and not os.getenv("TWIGGLE_PLAIN")
            and (sys.stdout.encoding or "").lower() in ("utf-8", "utf8"))


def show():
    width, height = shutil.get_terminal_size()
    term = os.getenv("TERM", "")
    styled = (sys.stdout.isatty() and term not in ("", "dumb")
              and not os.getenv("NO_COLOR") and not os.getenv("CI") and not os.getenv("TWIGGLE_PLAIN"))
    reset = "\033[0m" if styled else ""
    leaf = mint = ""
    if styled:
        leaf, mint = ("\033[38;5;155m", "\033[38;5;86m") if "256color" in term else ("\033[92m", "\033[96m")

    print()
    if width >= 28 and (sys.stdout.encoding or "").lower() in ("utf-8", "utf8"):
        title = WORDMARK
        if width < 60:
            subtitle = ("Git worktrees", "for parallel agents") if width >= 38 else ("", "")
            title = ("", "Twiggle", "", *subtitle, "", "")
        for row, (pixels, text) in enumerate(zip(SPROUT, title)):
            color = leaf if row < 3 else mint
            line = f"  {color}{pixels:<12}{reset}    {text}"
            print(line.rstrip())
        if styled and height >= 8 and not os.getenv("TWIGGLE_NO_ANIMATION"):
            # Only repaint the eyes. Leave the cursor below the logo between frames.
            try:
                for delay, eyes in ((0.07, "███▀▀██▀▀███"), (0.09, SPROUT[4])):
                    time.sleep(delay)
                    print(f"\033[3A\r  {mint}{eyes}{reset}\r\033[3B", end="", flush=True)
            except KeyboardInterrupt:
                return
    else:
        print("  Twiggle")
    print()
    for command, description in COMMANDS:
        suffix = f"  {description}" if width >= 52 else ""
        print(f"  {mint}{command:<17}{reset}{suffix}".rstrip())
    print()
