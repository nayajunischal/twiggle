"""Shared layout for Twiggle's full-screen terminal controls."""

from contextlib import suppress

import mascots
from welcome import cells, fit


class Frame:
    body = 7  # The first row below the header.

    def __init__(self, screen, keys, *, cursor=False):
        self.screen, self.keys = screen, keys
        self.bold, self.muted = keys.A_BOLD, keys.A_NORMAL
        self.selected = keys.A_REVERSE | self.bold
        self.warn = self.bold | keys.A_UNDERLINE
        # curses.wrapper starts color mode, whose pair zero can be white on black.
        if hasattr(keys, "use_default_colors"):
            with suppress(keys.error):
                keys.use_default_colors()
        with suppress(keys.error):
            keys.curs_set(int(cursor))
        if hasattr(keys, "set_escdelay"):
            keys.set_escdelay(35)
        self.measure()

    def measure(self, lines=26):
        height, width = self.screen.getmaxyx()
        self.height = min(height, lines)
        self.width = min(84, width - (4 if width >= 46 else 2 if width >= 42 else 1))
        self.top = (height - self.height) // 2
        self.left = (width - self.width) // 2

    def begin(self, lines=26):
        self.screen.erase()
        self.measure(lines)

    def put(self, y, x, text, style=0, width=None):
        remaining = self.width - x
        if width is not None:
            remaining = min(width, remaining)
        if remaining > 0 and x >= 0 and 0 <= y < self.height:
            # Clip by display cells. A resize can still race the final write.
            with suppress(self.keys.error):
                self.screen.addstr(self.top + y, self.left + x, fit(text, remaining), style)

    def header(self, title, project, subtitle, clock="", *, art=mascots.SPRIG):
        start = 14
        for y, line in enumerate(art, 1):
            self.put(y, 1, line, self.bold)
        if self.width - start < 35:
            clock = ""
        self.put(0, start, f"twiggle / {project}" if project else "twiggle",
                 width=self.width - start - len(clock) - 1)
        self.put(0, self.width - len(clock), clock)
        self.put(2, start, title, self.bold)
        self.put(4, start, subtitle)
        self.put(self.body - 1, 0, "─" * self.width)

    def row(self, y, active):
        style = self.selected if active else self.muted
        if active:
            self.put(y, 0, "›".ljust(self.width), style)
        return style

    def workspace(self, y, name="BRANCH", owner="OWNER", state="STATE", *, active=False, warning=False):
        style = self.row(y, active)
        last = self.width - 13
        middle = last - min(self.width // 3, 24) if self.width >= 50 else last
        self.put(y, 2, name, style, middle - 3)
        self.put(y, middle, owner, style, last - middle - 1)
        self.put(y, last, state, style or (self.warn if warning else self.bold))

    def footer(self, hints, compact, *, actions=""):
        self.put(self.height - (3 if actions else 2), 0, "─" * self.width)
        if actions:
            self.put(self.height - 2, 0, actions, self.bold)
        self.put(self.height - 1, 0, hints if cells(hints) <= self.width else compact, self.bold)
