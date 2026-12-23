"""Read-only worktree selection shared by the CLI and dashboard."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import welcome
from discovery import Refused, shown
from registry import Registry


def branch(row):
    return (row.get("branch") or "(detached)").removeprefix("refs/heads/")


def choices(reg):
    """Don't offer an idle directory under the name of its previous task."""
    with reg.locked(read_only=True):
        slots = {slot["path"]: (key, slot) for key, slot in reg.slots.items()}
        rows = []
        for path, info in reg.trees.items():
            if info.get("bare") or info.get("prunable") or not Path(path).is_dir():
                continue
            row = {"path": path, "branch": info.get("branch"), "kind": "external", "state": "protected"}
            if path == str(reg.primary):
                row["kind"] = "primary"
            if path in slots:
                key, slot = slots[path]
                if not slot.get("lease") or slot.get("pending"):
                    continue
                row.update(id=key, owner=slot.get("owner"), branch=slot["branch"],
                           kind="borrowed" if slot.get("borrowed") else "pool",
                           state="running" if reg.busy(key) else "reserved")
            rows.append(row)
        return rows


def verified(reg, row):
    """Recheck under a fresh lock after user input. Never hold it over a prompt or external command."""
    path = row["path"]
    if row["state"] in ("available", "review", "reclaimable"):
        raise Refused("Workspace unavailable. Refresh with r.")
    if not path.isprintable() or not os.path.isabs(path):
        raise Refused("Expected a printable absolute workspace path")
    with reg.locked(read_only=True):
        if key := row.get("id"):
            slot = reg.slots.get(key)
            if not slot or not slot.get("lease") or slot["path"] != path or slot["branch"] != row["branch"]:
                raise Refused("Workspace released or changed. Refresh and try again.")
            reg.confirm_branch(key, slot)
        else:
            info = reg.trees.get(path)
            if (not info or info.get("prunable") or info.get("bare") or info.get("branch") != row.get("branch")
                    or any(slot["path"] == path for slot in reg.slots.values())
                    or Path(path).resolve() != Path(path)):
                raise Refused("Worktree changed. Refresh and try again.")
            actual = Registry(path)
            if actual.root != Path(path) or actual.home != reg.home:
                raise Refused("Worktree registration changed")
    return path


def resolve(reg, target, *, pick=False):
    rows = choices(reg)
    if target is None and pick:
        if not welcome.interactive():
            raise Refused("use twiggle cd BRANCH or twiggle path BRANCH outside an interactive terminal")
        try:
            import curses
        except ImportError:
            raise Refused("picker requires curses; use twiggle cd BRANCH") from None
        try:
            row = curses.wrapper(lambda screen: picker(screen, curses, rows))
        except curses.error:
            raise Refused("picker unavailable; use twiggle cd BRANCH") from None
        return verified(reg, row) if row else None
    if target in (None, "main"):
        root = reg.primary if target else reg.root
        matches = [row for row in rows if row["path"] == str(root)]
    else:
        name = target.removeprefix("refs/heads/")
        matches = [row for row in rows if name and branch(row) == name]
        if not matches and name == target and name:
            matches = [row for row in rows if row.get("branch") and name in branch(row)]
    if not matches:
        raise Refused("no matching active worktree; check twiggle status for released or missing workspaces")
    if len(matches) > 1:
        raise Refused("ambiguous branch; use the full name: " + ", ".join(shown(branch(r)) for r in matches))
    return verified(reg, matches[0])


def picker(screen, curses, rows):
    """Search by branch, owner or directory. Keep terminal controls out of labels."""
    if hasattr(curses, "set_escdelay"):
        curses.set_escdelay(35)
    query, index = "", 0
    while True:
        height, width = screen.getmaxyx()
        if height < 6 or width < 28:
            raise Refused("enlarge the terminal to 28 × 6 or use twiggle cd BRANCH")
        screen.erase()
        matches = [r for r in rows if query.casefold() in
                   f"{branch(r)} {r.get('owner') or r['kind']} {r['path']}".casefold()]
        count = height - 5
        start = max(0, index - count + 1)
        screen.addstr(0, 0, "Go to workspace", curses.A_BOLD)
        screen.addstr(1, 0, welcome.fit(f"Search: {query}", width - 1))
        for i, row in enumerate(matches[start:start + count], start):
            active = i == index
            label = row["state"] if row.get("id") else row["kind"]
            name = branch(row) + ("  " + row["owner"] if row.get("owner") else "")
            line = f"{'›' if active else ' '} {label:<9} {name}"
            screen.addstr(3 + i - start, 0, welcome.fit(line, width - 1), curses.A_REVERSE if active else 0)
        detail = matches[index]["path"] if matches else "No matches. Backspace to edit."
        screen.addstr(height - 2, 0, welcome.fit(detail, width - 1))
        screen.addstr(height - 1, 0, welcome.fit("↑↓ Move  Enter Go  Esc Back", width - 1))
        screen.move(1, min(width - 1, 8 + welcome.cells(query)))
        key = screen.get_wch()
        if key in ("\x1b", "\x04"):
            return None
        if key in ("\r", "\n", curses.KEY_ENTER):
            if matches:
                return matches[index]
        elif key in (curses.KEY_UP, curses.KEY_DOWN, "\t"):
            index = (index + (-1 if key == curses.KEY_UP else 1)) % max(1, len(matches))
        elif key in ("\b", "\x7f", curses.KEY_BACKSPACE):
            query, index = query[:-1], 0
        elif isinstance(key, str) and key.isprintable():
            query, index = query + key, 0


def desktop(action, path):
    """Use platform tools with literal arguments, never interpolate a shell command."""
    mac = sys.platform == "darwin"
    if action == "c":
        tools = [("pbcopy",)] if mac else [("wl-copy",), ("xclip", "-selection", "clipboard"),
                                            ("xsel", "--clipboard", "--input")]
        message = "Path copied"
    elif action == "v":
        tools, message = [("code", path)], "Opened in VS Code"
    else:
        tools, message = [("open" if mac else "xdg-open", path)], "Opened in file manager"
    failed = []
    for tool in tools:
        if executable := shutil.which(tool[0]):
            try:
                subprocess.run([executable, *tool[1:]], input=os.fsencode(path) if action == "c" else b"",
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=4)
            except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
                # A Linux desktop can have Wayland and X11 tools installed
                # together, with only one clipboard reachable in this session.
                failed.append(tool[0])
                continue
            return message
    if failed:
        raise Refused(f"{', '.join(failed)} failed. Check desktop access.")
    raise Refused("Missing tool: " + " or ".join(t[0] for t in tools))
