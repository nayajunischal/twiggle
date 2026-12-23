"""Clone-wide capacity controls shared by the CLI and dashboard."""

import json
import os
import shutil
from contextlib import suppress

import mascots
import policy
import safepath
import welcome
from discovery import Refused, git
from orchestration import budget
from policy import PRESETS
from terminal_ui import Frame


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
    frame = Frame(screen, keys)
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

    while True:
        frame.begin(22)
        too_small = frame.height < 16 or frame.width < 40
        if too_small:
            frame.put(0, 0, "Enlarge to 42 × 16 or Esc to cancel")
        else:
            frame.header(mascots.REPAIR, "Workspace settings", reg.primary.name,
                         f"{reserved}/{len(pool)} slots reserved")
            y = frame.body
            value_x, range_x = frame.width // 2, frame.width - 9
            frame.put(y, 2, "LIMIT")
            frame.put(y, value_x, "VALUE")
            frame.put(y, range_x, "RANGE")
            for i, (kind, label) in enumerate(fields):
                _, low, high = policy.LIMITS[kind]
                line = y + 1 + i
                style = frame.row(line, row == i)
                frame.put(line, 2, label, style)
                frame.put(line, value_x, f"‹ {values[kind]:2} ›", style or frame.bold)
                frame.put(line, range_x, f"{low}–{high}", style)
            pair = (values["pool"], values["live"])
            preset = next((name for name, limits in PRESETS.items() if limits == pair), "custom")
            presets = y + (3 if frame.height == 16 else 4)
            frame.put(presets, 2, f"Preset: {preset.title()}", frame.bold)
            frame.put(presets + 1, 2, "  ".join(f"{i} {name.title()}" for i, name in enumerate(PRESETS, 1)))
            frame.put(frame.height - 4, 2, f"Pressure: {pressure or 'none'}")
            frame.put(frame.height - 3, 2, "Keeps existing workspaces and tasks.")
            frame.footer("↑↓ Select   ←→ Adjust   Enter Save   Esc Cancel",
                         "↑↓ Select ←→ Edit Enter Save Esc Cancel")
        screen.refresh()
        key = screen.getch()
        if key in (27, 4, ord("q"), ord("Q")):
            return None
        if too_small:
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
