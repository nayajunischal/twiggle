"""Read-only worktree selection shared by the CLI and dashboard."""

import os
import shutil
import subprocess
import sys
from contextlib import suppress
from pathlib import Path

import mascots
import welcome
from discovery import Refused, shown
from registry import Registry
from terminal_ui import Frame


def branch(row):
    if row.get("id"):
        return row.get("checked_out_branch") or row.get("branch") or "(detached)"
    return (row.get("branch") or "(detached)").removeprefix("refs/heads/")


def navigable(row):
    return row["state"] in ("protected", "reserved", "running") or (
        row["state"] == "review" and bool(row.get("checked_out_branch")))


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
                if (not slot.get("lease") or slot.get("pending") or info.get("locked")
                        or not info.get("branch", "").startswith("refs/heads/")):
                    continue
                current = branch(row)
                row.update(id=key, owner=slot.get("owner"), branch=slot["branch"],
                           kind="borrowed" if slot.get("borrowed") else "pool",
                           state="running" if reg.busy(key) else "reserved")
                if current != slot["branch"]:
                    row.update(state="review", checked_out_branch=current)
            rows.append(row)
        return rows


def verified(reg, row):
    """Recheck under a fresh lock after user input. Never hold it over a prompt or external command."""
    path = row["path"]
    if not navigable(row):
        raise Refused("Workspace unavailable. Refresh with r.")
    if not path.isprintable() or not os.path.isabs(path):
        raise Refused("Expected a printable absolute workspace path")
    with reg.locked(read_only=True):
        if key := row.get("id"):
            slot = reg.slots.get(key)
            if not slot or not slot.get("lease") or slot["path"] != path or slot["branch"] != row["branch"]:
                raise Refused("Workspace released or changed. Refresh and try again.")
            # Navigation can follow a branch switch, but never a stale selection.
            # Keep the original branch check for all lease-bound operations.
            info = reg.identify(key, slot)
            expected = row.get("checked_out_branch", slot["branch"])
            if info.get("branch") != "refs/heads/" + expected:
                raise Refused("Branch changed. Refresh and try again.")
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
            row = curses.wrapper(picker, curses, rows, reg.primary.name)
        except curses.error:
            raise Refused("picker unavailable; use twiggle cd BRANCH") from None
        return verified(reg, row) if row else None
    if target in (None, "main"):
        root = reg.primary if target else reg.root
        matches = [row for row in rows if row["path"] == str(root)]
    else:
        name = target.removeprefix("refs/heads/")
        matches = [row for row in rows if name and branch(row) == name]
        if not matches:
            reserved = [row for row in rows if row.get("checked_out_branch") and row["branch"] == name]
            if len(reserved) == 1:
                row = reserved[0]
                path = verified(reg, row)
                notice = f"Reserved for {shown(name)}; currently on {shown(branch(row))}"
                if not pick or target != name:
                    raise Refused(notice)
                print("twiggle: " + notice, file=sys.stderr)
                return path
            if reserved:
                raise Refused("ambiguous reservation; use the checked-out branch name")
        if not matches and name == target and name:
            matches = [row for row in rows if row.get("branch") and name in branch(row)]
    if not matches:
        raise Refused("no matching active worktree; check twiggle status for released or missing workspaces")
    if len(matches) > 1:
        raise Refused("ambiguous branch; use the full name: " + ", ".join(shown(branch(r)) for r in matches))
    return verified(reg, matches[0])


def picker(screen, curses, rows, project):
    """Search by branch, owner or directory. Keep terminal controls out of labels."""
    frame = Frame(screen, curses, cursor=True)
    query, index = "", 0
    while True:
        frame.begin(max(22, len(rows) + 16))
        if frame.height < 6 or frame.width < 27:
            frame.put(0, 0, "Enlarge to 28 × 6 or Esc")
            screen.refresh()
            if screen.get_wch() in ("\x1b", "\x04"):
                return None
            continue
        needle = query.casefold()
        matches = [r for r in rows if needle in
                   f"{branch(r)} {r.get('owner') or r['kind']} {r['path']}".casefold()
                   or (r.get("checked_out_branch") and needle in r["branch"].casefold())]
        small = frame.height < 13 or frame.width < 40
        if small:
            frame.put(0, 0, "Go to workspace", frame.bold)
            search, first = 1, 2
            frame.put(frame.height - 1, 0, "↑↓ Move  Enter Go  Esc Back", frame.bold)
        else:
            frame.header(mascots.SPRIG, "Go to workspace", project, f"{len(matches)} of {len(rows)} workspaces")
            search = frame.body
            first = search + (3 if frame.height >= 15 else 2)
            frame.workspace(first - 1)
            frame.footer("↑↓ Select   Enter Go   Ctrl+U Clear   Esc Cancel", "↑↓ Select   Enter Go   Esc Cancel")
        # Keep the end of a long query and its insertion point in view.
        visible = query[-frame.width:]
        while welcome.cells(visible) > frame.width - 11:
            visible = visible[1:]
        frame.put(search, 2, "Search: " + visible)
        detail = frame.height - (2 if small else 3)
        count = detail - first
        start = max(0, index - count + 1)
        for i, row in enumerate(matches[start:start + count], start):
            frame.workspace(first + i - start, branch(row), row.get("owner") or row["kind"],
                            row["state"], active=i == index)
        if matches:
            selected = matches[index]
            prefix = f"Reserved for {selected['branch']}  ·  " if selected.get("checked_out_branch") else ""
            frame.put(detail, 0, prefix + selected["path"])
        else:
            frame.put(first, 2, "No matches" if rows else "No active worktrees", frame.bold)
            frame.put(detail, 0, "Ctrl+U clears the search" if query else "Esc to return")
        with suppress(curses.error):
            screen.move(frame.top + search, frame.left + 10 + welcome.cells(visible))
        screen.refresh()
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
        elif key == "\x15":
            query, index = "", 0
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
