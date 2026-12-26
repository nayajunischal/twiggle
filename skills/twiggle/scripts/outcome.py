"""Report what a command did before anything that can fail after it.

Once a command's effect has happened (a process ran, a file moved, a backup
was deleted), that effect is the answer. Two rules follow, and every caller
uses the helpers here instead of its own variant:

- Cleanup after the effect is best effort. `Cleanup` records what it could
  not finish, and `Cleanup.report` adds one standard `cleanup_warning` to the
  result instead of failing the command.
- A command that fails after part of its effect happened raises `Partial`,
  which says first what is already done, so a caller never repeats it.

`complain` prints every failure, for a person and for a program.
"""

import json
import shlex
import sys

from discovery import Refused


def quietly(action, *args, **kwargs):
    """Best-effort cleanup that must not stop the steps after it, where a
    failure has nothing to report (for example, closing a descriptor)."""
    try:
        action(*args, **kwargs)
    except OSError:
        pass


class Cleanup:
    """Best-effort cleanup steps after a command's effect, and what they missed."""

    def __init__(self):
        self.missed = []  # "name (reason)"

    def __bool__(self):
        return bool(self.missed)

    def attempt(self, name, action, *args, **kwargs):
        """Run one step. True when it is done (or had nothing left to do)."""
        try:
            action(*args, **kwargs)
        except FileNotFoundError:
            return True
        except OSError as error:
            self.missed.append(f"{name} ({error.strerror or error})")
            return False
        return True

    def keep(self, name, reason):
        """Record a step skipped on purpose, for example to keep an ordering."""
        self.missed.append(f"{name} ({reason})")

    def report(self, result, remedy):
        """Add the standard warning to a result whose outcome is already set."""
        if self.missed:
            result["cleanup_warning"] = (f"the result above stands; Twiggle could not remove "
                                         f"{', '.join(self.missed)}. {remedy}")
        return result


class Partial(Refused):
    """A command that failed after part of its effect happened.

    Its message starts with what is already done, then what failed, then what
    to do. Wrapping a Partial merges the two, so the first line still lists
    everything already done."""

    def __init__(self, error, done, advice="", *, retryable=True, second=None, ask_user=None):
        """`retryable=False` means a plain retry would be refused or unsafe: a
        person has to look first. It sticks when wrapped. `second` names a
        second failure, such as a rollback that failed while handling the
        first, so neither hides the other."""
        if isinstance(error, Partial):
            self.done = [done, *error.done] if done else list(error.done)
            self.cause = error.cause
            self.advice = [*error.advice, advice] if advice else list(error.advice)
            self.retryable = error.retryable and retryable
        else:
            self.done = [done] if done else []
            self.cause = str(error)
            self.advice = [advice] if advice else []
            self.retryable = retryable
        if second:
            self.cause = f"{self.cause}; then {second}"
        super().__init__(str(self), like=error, ask_user=ask_user)
        if not self.retryable:
            self.code, self.then = "needs_recovery", None

    def __str__(self):
        lines = [f"Already done: {'; '.join(self.done)}."] if self.done else []
        return "\n".join([*lines, f"Then failed: {self.cause}", *self.advice])


REFUSAL = "twiggle-error: "


def complain(error, directory="."):
    """Print why a command failed. A program also gets one line of JSON after the
    message: a stable code and, where there is one safe answer, what to run."""
    from integration import in_chat, session_value

    print(f"twiggle: {error}", file=sys.stderr)
    if sys.stderr.isatty() and not in_chat():
        return
    # OSError and the rest have no code of their own: something failed unexpectedly.
    record = {"code": getattr(error, "code", "error")}
    # MCP clients have tools instead of a shell with this chat's identity.
    then = None if session_value("TWIGGLE_MCP_IDENTITY") else getattr(error, "then", None)
    for name, command in (("next", then), ("ask_user", getattr(error, "ask_user", None))):
        if command:
            here = ("-C", directory) if command[0] == "twiggle" and directory != "." else ()
            record[name] = shlex.join([command[0], *here, *command[1:]])
    print(REFUSAL + json.dumps(record), file=sys.stderr)


def complaint(stderr):
    """The message and code that `complain` printed, from a child's stderr."""
    code, lines = None, []
    for line in stderr.strip().splitlines():
        if line.startswith(REFUSAL):
            code = json.loads(line.removeprefix(REFUSAL))["code"]
        else:
            lines.append(line)
    return "\n".join(lines).removeprefix("twiggle: "), code
