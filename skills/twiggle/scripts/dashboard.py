"""Interactive, local view of public Twiggle reports. No background workers."""

import io
import time
from contextlib import redirect_stdout, suppress
from pathlib import Path

import integration
import navigation
import settings
import welcome
from discovery import Refused
from navigation import branch
from registry import Registry
from welcome import cells, clean, fit

# The menu has 21 columns by 8 rows for the weasel. Render the dots as
# ordinary text so light, dark and NO_COLOR terminals use the same artwork.
SPRIG = (
    "       ⢀⣤⣶⣶⣄",
    "      ⣠⣾⡏  ⢻⣷⣦⣤⣀⣀⣀⣀⣀",
    " ⣠⣤⣦⣤⡾⠛⠉      ⠉⠙⠻⣿⣿⣿⡇",
    "⢰⣿⠁ ⠉   ⢀⣤⣤⡄    ⣠⡿⢻⣿⠃",
    "⠘⢿⣦⡄   ⠠⠿⠁  ⠘⠷⠶⠟⢋⣴⡿⠃",
    "  ⣿⡇          ⣠⣴⡿⠋",
    "  ⠸⣿⣄⡀   ⢀⣀⣤⣶⠿⠛⠁",
    "   ⠈⠛⠻⠿⠿⠿⠛⠛⠉",
)
DASH = (
    "               ⣀⡀",
    "           ⣀⣀⣤⡾⠋⠹⠶⣦⣤⡄",
    "⢀⣤⣄    ⢀⣀⣀⣼⣏⠉⠁⡴⠒⢠⣠⣽⣿⠇",
    "⠸⣿⣿⡷⠶⠶⠾⠛⠉⠉⠉⠁   ⣠⣴⠾⠛⠁",
    " ⠙⠿⣦⣤⣄⡀    ⣀⣤⣶⣤⣬⣽⠇",
    "     ⣿⠃⢠⡶⠶⠛⠋⠁",
    "    ⠸⢧⡴⠟",
)
PEEK = (
    "           ⣀⣀⣠⣶⢶⣦⡄",
    "  ⣠⣤⣤⣤⣴⡶⠿⠛⠛⠛⠛⠋  ⢘⣿",
    " ⢸⣿⠁ ⠉⠁         ⠈⢻⣦",
    " ⠈⣿⡆  ⣤⡄  ⣀⣀ ⢺⡷   ⢿⡇",
    " ⣸⡟   ⠙⠃ ⡛⣿⣟⣠     ⣸⡇",
    " ⢻⣇⢠⣴⠶⣦⡀ ⠉⠁⠈ ⢀⣴⠶⣦⣤⣿⠃",
    "⠘⠛⠛⣿⡁ ⢸⣿⠛⠛⠛⠛⠛⣿⡇ ⢈⣿⠛⠛⠛",
    "   ⠘⠳⠶⠟⠃     ⠘⠻⠶⠾⠃",
)
SMALL_SNOOZE = (
    "⢀⡤⠒⣩⠭⠵⠦⢤⡀",
    "⢸⣴⣞⡁⠒⢂⣀⣼⡇",
    "⠈⠓⠬⠭⣉⠭⠿⠛⠁",
)
MENU = (
    ("Worktrees", "Branches, agents and previews", SPRIG),
    ("Activity", "CPU, memory, ports and queues", DASH),
    ("Doctor", "Check this project's setup", PEEK),
    ("Agents", "Connect your everyday chats", PEEK),
    ("Demo", "Try two tasks in a temporary repo", DASH),
)
HOSTS = {"claude": "Claude Code", "codex": "Codex CLI", "codex-app": "Codex App", "opencode": "OpenCode"}
ERRORS = (Refused, OSError, ValueError, KeyError)


def wrap(text, width):
    """Break prose at spaces, but keep all characters of a long path."""
    line = ""
    length = 0
    for char in clean(text):
        size = cells(char)
        if length + size > width:
            split = line.rfind(" ")
            if split > width // 2:
                yield line[:split]
                line = line[split + 1:]
            else:
                yield line
                line = ""
            length = cells(line)
            if not line and char == " ":
                continue
        line += char
        length += size
    yield line


def state(row, report):
    if row["state"] == "review":
        return "review"
    if row["state"] == "running":
        if "live" in row:
            live = row["live"].get("state", "running")
            return "live" if live == "running" else live
        if any(item["id"] == row["id"] for item in report["queue"]):
            return "queued"
    return row.get("agent", {}).get("state", row["state"])


def details(row, report):
    yield "Branch", branch(row)
    yield "Owner", row.get("owner") or row["kind"]
    yield "State", state(row, report)
    yield "Directory", row["path"]
    if row.get("id"):
        yield "Slot", row["id"]
    if live := row.get("live"):
        yield "Preview", live.get("url", "No URL reported")
        yield "Revision", live["commit"][:12] + ("  matched" if live["revision_matches"] else "  unverified")
    if "allocated_kib" in row:
        size = row["allocated_kib"]
        yield "Allocated", f"{size / 1024:.1f} MiB" if size is not None else "Unknown"
    for label, key in (("Requested", "requested_components"), ("Prepared", "recorded_components")):
        if row.get(key):
            yield label, ", ".join(row[key])
    for key in ("reason", "review"):
        if row.get(key):
            yield "Review", row[key]
    for item in report["usage"]["processes"]:
        if item["path"] == row["path"]:
            yield "Process", process_line(item)


def process_line(item):
    ports = ", ".join(f":{s['port']}" for s in item["listeners"])
    control = "managed" if item["managed"] else "unmanaged"
    return (f"{item['program']} {item['pid']}  {control}  {item['cpu_pct']:.1f}%  "
            f"{item['rss_kib'] / 1024:.1f} MiB  {ports}")


def activity(report):
    usage, resources = report["usage"], report["resources"]
    if usage["scan"] != "ok":
        yield "Incomplete", usage["scan"]
    if "cpu_pct" in usage:
        yield "Processes", f"{usage['cpu_pct']:.1f}% CPU   {usage['rss_kib'] / 1024:.1f} MiB RSS"
    yield "Volume", f"{usage['disk_free_kib'] / 1024**2:.1f} GiB free"
    signals = ", ".join(k for k, v in resources["pressure"].items() if v)
    yield "Scheduling", f"{resources['scheduled_limit']} live slots  ·  pressure: {signals or 'none detected'}"
    counts, npm = report["activity"], report["deps_totals"]
    yield "Worktrees", f"{counts.get('reused', 0)} reused   {counts.get('released', 0)} released"
    yield "npm", "   ".join(f"{npm.get(k, 0)} {k}" for k in ("installed", "restored", "reused"))
    for kind, pool in report["services"]["pools"].items():
        yield kind, f"{pool['users']} active   {pool['launches']} launches"
    for item in report["queue"]:
        yield "Waiting", f"{item['id']}   {item['priority']}   {item['wait_s']:.0f}s"
    yield "", ""
    if not usage["processes"]:
        yield "Listeners", "No matching processes visible"
    for item in usage["processes"]:
        yield "Process", process_line(item)
        yield "", item["path"]


def diagnostics(result):
    yield "Doctor", "Needs attention" if result["issues"] else "No issues found"
    for issue in result["issues"]:
        yield "Review", issue
    yield "", ""
    yield "Project", result["root"]
    yield "Runtime", f"{result['git']}   Python {result['python']}"
    yield "Detected", ", ".join(result["profile"]["detected"]) or "No recognized setup files"
    yield "Tools", ", ".join(k for k, path in result["tools"].items() if path) or "None on PATH"
    for host, path in result["host_executables"].items():
        yield HOSTS[host], path or "Not on PATH"


def agent_guide(reg, enabled):
    yield "Chat setup", "Claude Code, Codex CLI, Codex App and OpenCode"
    paths = integration.setup(check=True)
    for path, ready in paths.items():
        label = "Update" if ready is None else "Ready" if ready else "Missing"
        yield label, path.replace(str(Path.home()), "~", 1)
    if not all(paths.values()):
        yield "Install", "Run twiggle setup to link the skill and add personal instructions."
    yield "", ""
    if reg:
        yield "Clone", reg.root
        yield "Routing", ("On" if enabled else "Off") + "   ·   e to change for this clone"
    else:
        yield "Clone", "Open Twiggle in a Git project to enable chat routing."
    yield "", ""
    yield "New chat", "Ask: Fix the greeting and run its test."
    yield "Access", "Approve the skill, Git and task directory when prompted."


class Dashboard:
    def __init__(self, screen, curses, directory, sample, doctor):
        self.screen, self.keys = screen, curses
        self.directory, self.sample, self.doctor = directory, sample, doctor
        self.page = self.index = self.offset = 0
        self.watch = self.detail = self.confirm = False
        self.reg = self.report = None
        self.lines = []
        self.updated = 0
        self.error = ""
        self.notice = ""
        self.bold, self.muted = curses.A_BOLD, curses.A_NORMAL
        self.accent = self.bold
        self.warn = self.bold | curses.A_UNDERLINE
        self.selected = curses.A_REVERSE | self.bold
        with suppress(curses.error):
            curses.curs_set(0)
        if hasattr(curses, "set_escdelay"):
            curses.set_escdelay(35)

    def put(self, y, x, text, style=0, width=None):
        remaining = self.width - x
        if remaining > 0 and 0 <= y < self.height:
            # The window may resize between measuring and drawing.
            with suppress(self.keys.error):
                self.screen.addstr(y, self.left + x, fit(text, min(width or remaining, remaining)), style)

    def home(self):
        top = (self.height - 16) // 2
        x = max(0, (self.width - 53) // 2)
        for y, line in enumerate(MENU[self.index][2]):
            self.put(top + y, x + 2, line)
        self.put(top + 2, x + 27, "twiggle", self.bold)
        self.put(top + 4, x + 27, "Git worktrees", self.muted)
        self.put(top + 5, x + 27, "for parallel agents" if self.width >= 46 else "for agents", self.muted)
        for i, (name, hint, _) in enumerate(MENU):
            y = top + 9 + i
            style = self.selected if self.index == i else 0
            self.put(y, x, " " * min(53, self.width), style)
            self.put(y, x + 1, f"{'›' if style else ' '} {i + 1}  {name}", style or self.accent)
            self.put(y, x + 18, hint, style or self.muted)
        self.put(top + 15, x, " ↑↓ choose  ↵ open  s settings  ? help  q quit", self.muted)

    def load(self, disk=False):
        self.error = ""
        self.lines = []
        previous = self.selected_row() if self.report else None
        self.reg = self.report = None
        self.put(self.height - 1, 0, (" Measuring disk…" if disk else " Loading…").ljust(self.width), self.accent)
        self.screen.refresh()
        try:
            if self.page == 6:
                self.lines = [(f"twiggle {name}", hint) for name, hint in welcome.COMMANDS.items() if " " not in name] + [
                    ("twiggle disable", "Turn off chat routing for this clone"),
                    ("twiggle gc", "Preview idle workspace cleanup"),
                ]
            elif self.page == 5:
                from demo import demonstrate

                with redirect_stdout(io.StringIO()) as stream:
                    demonstrate(Path(__file__).with_name("twiggle.py"))
                self.lines = [("Demo", line) for line in stream.getvalue().splitlines()]
            elif self.page == 4:
                with suppress(Refused):
                    self.reg = Registry(self.directory)
                self.enabled = integration.enabled(self.reg) if self.reg else None
                self.lines = list(agent_guide(self.reg, self.enabled))
            else:
                self.reg = Registry(self.directory)
                self.report = self.sample(self.reg, disk=disk)
                if self.page == 1 and previous:
                    rows = self.report["worktrees"]
                    self.index = next((i for i, row in enumerate(rows) if row["path"] == previous["path"]), 0)
                    if self.selected_row()["path"] != previous["path"]:
                        self.detail = False
                if self.page == 2:
                    self.lines = list(activity(self.report))
                elif self.page == 3:
                    self.lines = list(diagnostics(self.doctor(self.reg, self.report)))
        except ERRORS as error:
            self.error = str(error)
            self.watch = self.detail = False
        self.updated = time.monotonic()
        self.clock = time.strftime("%H:%M:%S")

    def selected_row(self):
        return self.report["worktrees"][self.index]

    def navigate(self, page):
        self.page, self.index, self.offset = page, 0, 0
        self.detail = self.watch = self.confirm = False
        self.report = None
        if page:
            self.load()

    def worktrees(self):
        report = self.report
        rows = report["worktrees"]
        pool, live = report["pool"], report["live"]
        meter = "▰" * pool + "▱" * (report["pool_limit"] - pool)
        sizes = f"{pool}/{report['pool_limit']}   {report['available']} idle"
        previews = f"Live {live}/{report['live_limit']}   {len(report['queue'])} queued"
        line = f"Pool  {meter}  {sizes}    {previews}"
        self.put(5, 0, line if len(line) <= self.width else f"Pool {sizes}  {previews}", self.bold)
        label = self.width - 14 - min(self.width // 3, 24)
        self.put(7, 2, "BRANCH", self.muted)
        self.put(7, label, "OWNER", self.muted)
        self.put(7, self.width - 13, "STATE", self.muted)
        first = max(0, self.index - (self.height - 15))
        for y, row in enumerate(rows[first:first + self.height - 14], 8):
            active = row is self.selected_row()
            style = self.selected if active else 0
            self.put(y, 0, " " * self.width, style)
            self.put(y, 0, ("› " if active else "  ") + branch(row), style, label - 1)
            self.put(y, label, row.get("owner") or row["kind"], style, self.width - label - 14)
            name = state(row, report)
            color = self.warn if name in ("review", "interrupted", "orphaned", "unattended") else self.accent
            self.put(y, self.width - 13, name, style or color)
        row = self.selected_row()
        self.put(self.height - 5, 0, f"{self.index + 1}/{len(rows)}  {row['path']}", self.muted)
        note = row.get("reason") or row.get("review") or row.get("live", {}).get("url")
        if not note and "allocated_kib" in row and row["allocated_kib"] is not None:
            note = f"Disk  {row['allocated_kib'] / 1024:.1f} MiB allocated"
        if not note and not pool:
            note = "No slots yet. Press 4 for agent setup."
        if not note:
            usage = [p for p in report["usage"]["processes"] if p["path"] == row["path"]]
            note = process_line(usage[0]) if usage else "Enter for checkout details"
        self.put(self.height - 4, 0, note, self.accent)
        if report["usage"]["scan"] != "ok":
            self.put(self.height - 3, 0, "Incomplete process scan. Press 3 for details.", self.warn)
        elif row.get("live") and not row["live"]["revision_matches"]:
            self.put(self.height - 3, 0, "Preview revision unverified", self.warn)

    def text(self, lines):
        content = [(label if i == 0 else "", line) for label, value in lines
                   for i, line in enumerate(wrap(value, self.width - 18))]
        count = self.height - 8
        self.offset = max(0, min(self.offset, len(content) - count))
        for y, (label, value) in enumerate(content[self.offset:self.offset + count], 5):
            self.put(y, 0, label, self.warn if label in ("Review", "Missing", "Incomplete") else self.accent)
            self.put(y, 18, value)
        if len(content) > count:
            self.put(self.height - 3, 0, f"↑↓ scroll   {self.offset + count}/{len(content)}", self.muted)

    def draw(self):
        self.screen.erase()
        self.height, w = self.screen.getmaxyx()
        self.width = min(108, w - 4)
        self.left = (w - self.width) // 2
        if self.width < 42 or self.height < 17:
            self.put(0, 0, "Enlarge to 46 × 17  ·  q quit", self.accent)
        elif not self.page:
            self.home()
        else:
            idle = self.page == 1 and self.report and self.selected_row()["state"] == "available"
            for y, line in enumerate(SMALL_SNOOZE if idle else welcome.SMALL_SPRIG):
                self.put(y, 0, line)
            title = self.reg.root.name if self.reg else "Local"
            start = welcome.MARK_WIDTH
            if self.width >= 54:
                self.put(1, start, "twiggle", self.bold)
                start += len("twiggle  ")
            self.put(1, start, title, self.bold, self.width - start - 17)
            self.put(1, self.width - 15, ("watch  " if self.watch else "       ") + self.clock, self.muted)
            x = 0
            for i, (name, _, _) in enumerate(MENU[:4], 1):
                short = ("Trees", "Stats", "Check", "Chats")
                tab = f" {i} {name if self.width >= 50 else short[i - 1]} "
                self.put(3, x, tab, self.selected if self.page == i else self.muted)
                x += len(tab) + 1
            hints = "Esc back   ? commands   q quit"
            if self.error:
                self.text([("Review", self.error), ("Next", "Check the project or press Esc for the menu.")])
                hints = "r retry   Esc back   q quit" if self.page <= 4 else hints
            elif self.confirm:
                action = "Disable" if self.enabled else "Enable"
                self.text([("Confirm", f"{action} chat routing in this clone?"), ("Clone", self.reg.root),
                           ("Scope", "Local Git config, shared by this clone's worktrees.")])
                hints = "y confirm   Esc cancel"
            elif self.page == 1 and not self.detail:
                self.worktrees()
                hints = "↑↓ select  ↵ details  s settings  d disk  r refresh  w watch  Esc menu  q quit"
                if self.width < len(hints):
                    hints = "↑↓  ↵ view  s settings  d  r  w  Esc  q"
            else:
                self.text(details(self.selected_row(), self.report) if self.detail else self.lines)
                if self.page in (1, 2):
                    hints = "r refresh  w watch  Esc back  q quit"
                elif self.page == 4 and self.reg:
                    hints = "e change routing   r refresh   Esc back   q quit"
            if self.page == 1 and not self.error:
                actions = "g go   o open folder   c copy path   v VS Code"
                if self.width < len(actions):
                    actions = "g go  o open  c copy path  v VS Code"
                if idle:
                    actions = "Idle slot · no active task to open"
                elif self.selected_row()["state"] == "reclaimable":
                    actions = "Missing folder · slot freed automatically when needed"
                elif self.selected_row()["state"] == "review":
                    actions = "Review required · navigation unavailable"
                self.put(self.height - 2, 0, self.notice or actions, self.bold)
            else:
                self.put(self.height - 2, 0, "─" * self.width, self.muted)
            self.put(self.height - 1, 0, hints, self.accent)
        self.screen.refresh()

    def handle(self, key):
        c = self.keys
        self.notice = ""
        if self.width < 42 or self.height < 17:
            self.confirm = False
            return
        if self.confirm:
            self.confirm = False
            if key == ord("y"):
                try:
                    integration.configure(self.reg, not self.enabled)
                    self.load()
                except ERRORS as error:
                    self.error = str(error)
        elif key == 27:
            if self.detail:
                self.detail, self.offset = False, 0
            else:
                self.navigate(0)
        elif ord("1") <= key <= ord("4") or (not self.page and key == ord("5")):
            self.navigate(key - ord("0"))
        elif key == ord("?"):
            self.navigate(6)
        elif key == ord("s"):
            try:
                saved = settings.edit(self.screen, c, Registry(self.directory))
                if saved:
                    self.navigate(1)
                    self.notice = f"Saved · {saved['pool']} slots · {saved['live']} live commands"
            except ERRORS as error:
                if not self.page:
                    self.navigate(1)
                self.error = str(error)
                self.watch = False
        elif key in (c.KEY_LEFT, c.KEY_RIGHT, 9) and self.page:
            self.navigate((self.page - 1 + (-1 if key == c.KEY_LEFT else 1)) % 4 + 1)
        elif key in (c.KEY_UP, c.KEY_DOWN, ord("j"), ord("k")):
            step = -1 if key in (c.KEY_UP, ord("k")) else 1
            if not self.page:
                self.index = (self.index + step) % len(MENU)
            elif self.page == 1 and not self.detail and not self.error:
                self.index = (self.index + step) % len(self.report["worktrees"])
            else:
                self.offset += step
        elif key in (10, 13, c.KEY_ENTER):
            if not self.page:
                self.navigate(self.index + 1)
            elif self.page == 1 and not self.error:
                self.detail, self.offset = not self.detail, 0
        elif key == ord("e") and self.page == 4 and self.reg and not self.error:
            self.offset = 0
            self.confirm = True
        elif self.page == 1 and not self.error and key in (ord("g"), ord("o"), ord("c"), ord("v")):
            try:
                path = navigation.verified(self.reg, self.selected_row())
                if key == ord("g"):
                    return path
                self.notice = navigation.desktop(chr(key), path)
            except ERRORS as error:
                self.notice = str(error)
        elif key == ord("d") and self.page == 1:
            self.load(disk=True)
        elif key == ord("w") and self.page in (1, 2) and not self.error:
            self.watch = not self.watch
        elif key == ord("r") and 1 <= self.page <= 4:
            self.load()

    def run(self):
        self.height, self.width = self.screen.getmaxyx()
        self.left = 0
        self.navigate(1)
        if self.reg is None:
            self.navigate(0)
        while True:
            self.draw()
            self.screen.timeout(1000 if self.watch else -1)
            key = self.screen.getch()
            if key in (ord("q"), ord("Q"), 4):
                return
            if key != -1:
                if path := self.handle(key):
                    return path
            if self.watch and time.monotonic() - self.updated >= 5:
                self.load()


def open_ui(directory, sample, doctor):
    if welcome.interactive():
        try:
            import curses
        except ImportError:
            pass
        else:
            try:
                return curses.wrapper(lambda screen: Dashboard(screen, curses, directory, sample, doctor).run())
            except curses.error:
                pass
    welcome.show(directory)
