"""Report what a command did before anything that can fail after it.

Once a command's effect has happened (a process ran, a file moved, a backup
was deleted), that effect is the answer. Two rules follow, and every caller
uses the helpers here instead of its own variant:

- Cleanup after the effect is best effort. `Cleanup` records what it could
  not finish, and `Cleanup.report` adds one standard `cleanup_warning` to the
  result instead of failing the command.
- A command that fails after part of its effect happened raises `Partial`,
  which says first what is already done, so a caller never repeats it.
"""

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

    def __init__(self, error, done, advice="", *, retryable=True, then=None):
        """`retryable=False` means a plain retry would be refused or unsafe: a
        person has to look first. It sticks when wrapped. `then` names a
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
        if then:
            self.cause = f"{self.cause}; then {then}"
        super().__init__(str(self))

    def __str__(self):
        lines = [f"Already done: {'; '.join(self.done)}."] if self.done else []
        return "\n".join([*lines, f"Then failed: {self.cause}", *self.advice])
