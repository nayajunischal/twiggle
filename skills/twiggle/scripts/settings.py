"""Clone-wide capacity controls shared by the CLI and dashboard."""

import json
import os
import shutil
from contextlib import suppress

import policy
import safepath
import welcome
from discovery import Refused, git
from orchestration import budget
from policy import PRESETS


def save(reg, changes, *, expected=None):
    """Stage both keys under Git's lock so readers never see a half-applied preset."""
    folder = reg.home.parent
    with safepath.directory(folder) as parent:
        try:
            lock = os.open("config.lock", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=parent)
        except FileExistsError as error:
            raise Refused("Git config is locked; retry when the other writer finishes") from error
        try:
            with os.fdopen(lock, "wb") as target:
                if expected is not None and policy.read_limits(reg.root) != expected:
                    raise Refused("capacity changed while editing; reopen settings and try again")
                policy.read_limits(reg.root, replacing=changes, config=folder / "config")
                with safepath.open_file(parent, "config", what="Git config") as (source, info):
                    with os.fdopen(source, "rb", closefd=False) as stream:
                        shutil.copyfileobj(stream, target)
            for kind, value in changes.items():
                git(reg.root, "config", "--file", str(folder / "config.lock"), "--replace-all",
                    f"twiggle.{kind}Limit", str(value))
            with safepath.open_file(parent, "config.lock", what="staged Git config") as (fd, staged):
                if staged.st_nlink != 1 or staged.st_uid != os.getuid():
                    raise Refused("unexpected staged Git config")
                os.fchmod(fd, info.st_mode & 0o777)
                os.fsync(fd)
            os.replace("config.lock", "config", src_dir_fd=parent, dst_dir_fd=parent)
        except BaseException:
            with suppress(FileNotFoundError):
                os.unlink("config.lock", dir_fd=parent)
            raise
    return policy.limits(reg.root, fresh=True)


def edit(screen, keys, reg):
    """Return to the calling terminal or dashboard on save or cancellation."""
    with suppress(keys.error):
        keys.curs_set(0)
    if hasattr(keys, "set_escdelay"):
        keys.set_escdelay(35)
    screen.timeout(-1)
    resources = budget(reg.root)
    original = policy.limits(reg.root)
    values = original.copy()
    with reg.locked(read_only=True):
        pool = [s for s in reg.slots.values() if not s.get("borrowed")]
        reserved = sum(bool(s.get("lease")) for s in pool)
    pressure = ", ".join(name + ("?" if state is None else "")
                         for name, state in resources["pressure"].items() if state is not False)
    fields = (("pool", "Workspace slots"), ("live", "Live commands"))
    row = 0

    def put(y, text, style=0):
        with suppress(keys.error):
            screen.addstr(top + y, left, welcome.fit(text, width - left - 1), style)

    while True:
        screen.erase()
        height, width = screen.getmaxyx()
        compact = height < 16 or width < 42
        left, top = max(0, (width - 50) // 2), max(0, (height - 16) // 2)
        if compact:
            put(0, "Enlarge to 42 × 16 or Esc to cancel")
        else:
            put(0, "Workspace settings", keys.A_BOLD)
            put(1, f"This clone · {reg.primary.name}")
            for i, (kind, label) in enumerate(fields):
                _, low, high = policy.LIMITS[kind]
                put(3 + i, f"  {label:<18} ‹ {values[kind]:2} ›    {low}–{high}  ",
                    keys.A_REVERSE | keys.A_BOLD if row == i else 0)
            pair = (values["pool"], values["live"])
            preset = next((name for name, limits in PRESETS.items() if limits == pair), "custom")
            put(6, f"Preset: {preset}")
            put(7, "   ".join(f"{i} {name.title()}" for i, name in enumerate(PRESETS, 1)))
            put(9, f"{reserved} reserved · {len(pool)} managed workspaces")
            put(10, f"Pressure: {pressure or 'none'}")
            put(11, "Keeps existing workspaces and live tasks.")
            put(13, "↑↓ Select   ←→ Adjust")
            put(14, "Enter Save   Esc Cancel", keys.A_BOLD)
        screen.refresh()
        key = screen.getch()
        if key in (27, 4, ord("q"), ord("Q")):
            return None
        if compact:
            continue
        if key in (keys.KEY_UP, keys.KEY_DOWN, 9, ord("j"), ord("k")):
            row = 1 - row
        elif key in (keys.KEY_LEFT, keys.KEY_RIGHT, ord("h"), ord("l")):
            kind = fields[row][0]
            _, low, high = policy.LIMITS[kind]
            delta = -1 if key in (keys.KEY_LEFT, ord("h")) else 1
            values[kind] = max(low, min(high, values[kind] + delta))
        elif ord("1") <= key < ord("1") + len(PRESETS):
            values["pool"], values["live"] = list(PRESETS.values())[key - ord("1")]
        elif key in (10, 13, keys.KEY_ENTER):
            changes = {k: v for k, v in values.items() if v != original[k]}
            return save(reg, changes, expected=original) if changes else None


def configure(reg, args, parser):
    changes = {}
    for kind, flag in (("pool", "slots"), ("live", "live")):
        value = getattr(args, flag)
        if value is not None:
            _, low, high = policy.LIMITS[kind]
            if not low <= value <= high:
                parser.error(f"--{flag} must be from {low} to {high}")
            changes[kind] = value
    if args.preset or args.reset:
        if changes:
            parser.error("use --preset or --reset separately from --slots and --live")
        changes["pool"], changes["live"] = PRESETS[args.preset or "standard"]
    if changes:
        values = save(reg, changes)
    elif not args.json and welcome.interactive():
        try:
            import curses
        except ImportError:
            values = policy.limits(reg.root, fresh=True)
        else:
            try:
                values = curses.wrapper(edit, curses, reg)
            except curses.error:
                values = policy.limits(reg.root, fresh=True)
            if values is None:
                print("Workspace settings unchanged.")
                return 0
    else:
        values = policy.limits(reg.root, fresh=True)
    if args.json:
        print(json.dumps({"pool_limit": values["pool"], "live_limit": values["live"]}))
    else:
        print(f"Workspace slots: {values['pool']}   Live commands: {values['live']}")
    return 0
