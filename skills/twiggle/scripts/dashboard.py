"""Interactive, local view of public Twiggle reports. No background workers."""

import io
import time
from contextlib import redirect_stdout, suppress
from pathlib import Path

import integration
import mascots
import navigation
import settings
import welcome
from discovery import Refused
from navigation import branch
from registry import Registry
from terminal_ui import Frame
from welcome import cells, clean

MENU = (
    ("Worktrees", "Branches, agents and previews", mascots.SPRIG),
    ("Activity", "CPU, memory, ports and queues", mascots.POCKET),
    ("Doctor", "Check this project's setup", mascots.SPRIG),
    ("Agents", "Connect your everyday chats", mascots.POCKET),
    ("Demo", "Try two tasks in a temporary repo", mascots.SPRIG),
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


def overview_pose(report):
    """Use the current sample, excluding queued commands and idle reservations."""
    active = 0
    for row in report["worktrees"]:
        if row["state"] == "running" and state(row, report) in ("running", "live", "attached"):
            active += 1
            if active == 2:
                return mascots.CREW
    return mascots.ON_IT if active else mascots.SPRIG


def details(row, report):
    yield "Branch", branch(row)
    if row.get("checked_out_branch"):
        yield "Reserved for", row["branch"]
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


class Dashboard(Frame):
    def __init__(self, screen, curses, directory, sample, doctor):
        super().__init__(screen, curses)
        self.directory, self.sample, self.doctor = directory, sample, doctor
        self.page = self.index = self.offset = 0
        self.watch = self.detail = self.confirm = False
        self.reg = self.report = None
        self.lines = []
        self.updated = 0
        self.error = ""
        self.notice = ""
        self.project = ""
        self.accent = self.bold

    def home(self):
        self.header(MENU[self.index][2], "Dashboard", self.project, "Git worktrees")
        for i, (name, hint, _) in enumerate(MENU):
            y = self.body + 1 + i
            style = self.row(y, self.index == i)
            self.put(y, 2, f"{i + 1}  {name}", style or self.bold)
            self.put(y, 18, hint, style)
        self.footer("↑↓ Select   Enter Open   s Settings   ? Help   q Quit", "↑↓ Select  Enter Open  s Settings  ?  q")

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
                self.project = self.reg.primary.name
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
        self.workspace(self.body + 2)
        count = self.height - self.body - 9
        first = max(0, self.index - count + 1)
        for y, row in enumerate(rows[first:first + count], self.body + 3):
            name = state(row, report)
            self.workspace(y, branch(row), row.get("owner") or row["kind"], name,
                           active=row is self.selected_row(), warning=name in ("review", "interrupted", "orphaned", "unattended"))
        row = self.selected_row()
        self.put(self.height - 6, 0, f"{self.index + 1}/{len(rows)}  {row['path']}", self.muted)
        note = row.get("reason") or row.get("review") or row.get("live", {}).get("url")
        if row.get("checked_out_branch"):
            note = f"Reserved for {row['branch']}  ·  Branch changed"
        if not note and "allocated_kib" in row and row["allocated_kib"] is not None:
            note = f"Disk  {row['allocated_kib'] / 1024:.1f} MiB allocated"
        if not note and not report["pool"]:
            note = "No slots yet. Press 4 for agent setup."
        if not note:
            usage = [p for p in report["usage"]["processes"] if p["path"] == row["path"]]
            note = process_line(usage[0]) if usage else "Enter for checkout details"
        self.put(self.height - 5, 0, note, self.accent)
        if report["usage"]["scan"] != "ok":
            self.put(self.height - 4, 0, "Incomplete process scan. Press 3 for details.", self.warn)
        elif row.get("live") and not row["live"]["revision_matches"]:
            self.put(self.height - 4, 0, "Preview revision unverified", self.warn)

    def text(self, lines):
        content = [(label if i == 0 else "", line) for label, value in lines
                   for i, line in enumerate(wrap(value, self.width - 18))]
        count = self.height - self.body - (6 if self.detail else 5)
        self.offset = max(0, min(self.offset, len(content) - count))
        for y, (label, value) in enumerate(content[self.offset:self.offset + count], self.body + 2):
            self.put(y, 0, label, self.warn if label in ("Review", "Missing", "Incomplete") else self.accent)
            self.put(y, 18, value)
        if len(content) > count:
            self.put(self.body + 2 + count, 0, f"↑↓ Scroll   {self.offset + count}/{len(content)}", self.muted)

    def draw(self):
        lines = 26 if self.page else 22
        if self.page == 1 and self.report:
            lines = max(lines, 19 + len(self.report["worktrees"]))
        self.begin(lines)
        if self.width < 42 or self.height < 17:
            self.put(0, 0, "Enlarge to 46 × 17  ·  q quit", self.accent)
        elif not self.page:
            self.home()
        else:
            idle = self.page == 1 and self.report and self.selected_row()["state"] == "available"
            title, subtitle, pose = (MENU[self.page - 1] if self.page <= len(MENU)
                                     else ("Commands", "Twiggle command guide", mascots.SPRIG))
            if self.page in (1, 2) and self.report:
                pose = overview_pose(self.report)
            elif self.page == 5 and self.lines and not self.error:
                # Only a completed demonstrate() publishes its output to this page.
                pose, subtitle = mascots.ALL_DONE, "Demo completed successfully"
            if self.page == 1 and self.report:
                r = self.report
                title = "Workspace details" if self.detail else "Worktrees"
                if self.detail:
                    pose = mascots.PEEK
                elif idle:
                    pose, title = mascots.POCKET, "Idle workspace"
                subtitle = f"Pool {r['pool']}/{r['pool_limit']}  Live {r['live']}/{r['live_limit']}"
                if self.width >= 76:
                    subtitle += f"  ·  {r['available']} idle  {len(r['queue'])} queued"
            self.header(pose, title, self.project, subtitle,
                        ("watch  " if self.watch else "") + self.clock)
            x = 0
            for i, (name, _, _) in enumerate(MENU[:4], 1):
                short = ("Trees", "Stats", "Check", "Chats")
                tab = f" {i} {name if self.width >= 50 else short[i - 1]} "
                self.put(self.body, x, tab, self.selected if self.page == i else self.muted)
                x += len(tab) + 1
            hints = "Esc Back   ? Commands   q Quit"
            compact = "Esc Back   q Quit"
            actions = ""
            if self.error:
                self.text([("Review", self.error), ("Next", "Check the project or press Esc for the menu.")])
                hints = "r Retry   Esc Back   q Quit" if self.page <= 4 else hints
            elif self.confirm:
                action = "Disable" if self.enabled else "Enable"
                self.text([("Confirm", f"{action} chat routing in this clone?"), ("Clone", self.reg.root),
                           ("Scope", "Local Git config, shared by this clone's worktrees.")])
                hints = "y Confirm   Esc Cancel"
            elif self.page == 1 and not self.detail:
                self.worktrees()
                hints = "↑↓ Select  Enter View  s Settings  d Disk  r Refresh  w Watch  Esc Menu  q Quit"
                if self.width < len(hints):
                    hints = "↑↓ Select  Enter View  s Settings  d Disk  r Refresh  w Watch  Esc  q"
                compact = "↑↓ Select  Enter View  s Settings  Esc  q"
            else:
                self.text(details(self.selected_row(), self.report) if self.detail else self.lines)
                if self.page in (1, 2):
                    hints = "r Refresh  w Watch  Esc Back  q Quit"
                elif self.page == 4 and self.reg:
                    hints = "e Change routing   r Refresh   Esc Back   q Quit"
                    compact = "e Routing  r Refresh  Esc Back  q Quit"
            if self.page == 1 and not self.error:
                actions = "g Go   o Open folder   c Copy path   v VS Code"
                if self.width < len(actions):
                    actions = "g Go  o Open  c Copy path  v VS Code"
                if idle:
                    actions = "Idle slot · no active task to open"
                elif self.selected_row()["state"] == "reclaimable":
                    actions = "Missing folder · slot freed automatically when needed"
                elif not navigation.navigable(self.selected_row()):
                    actions = "Review required · navigation unavailable"
                actions = self.notice or actions
            self.footer(hints, compact, actions=actions)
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
