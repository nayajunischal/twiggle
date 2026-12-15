"""Personal skill discovery and clone-local opt-in for an already open agent."""

import os
import secrets
import tempfile
from pathlib import Path

from discovery import Refused, git

SKILL = Path(__file__).resolve().parents[1]
KEY = "twiggle.enabled"
BEGIN = b"<!-- twiggle:begin -->"
END = b"<!-- twiggle:end -->"
RULE = b"""

<!-- twiggle:begin -->
## Twiggle (opted-in Git clones only)

Before editing for a coding task in Git, check `git config --local --bool --default false --get twiggle.enabled`.
Only if true, load the `twiggle` skill even for ordinary build/fix requests.
Use the existing chat. Check its existing lease first; never nest a host worktree.
For new independent edits from the primary checkout, use `twiggle work HOST task/short-name`
and edit and test only at the returned path. Keep the lease private.
If blocked, stop and explain rather than editing the primary checkout.
Read-only questions need no workspace. Never enable a clone on the user's behalf unless asked.
<!-- twiggle:end -->
"""


def enabled(reg):
    return git(reg.root, "config", "--local", "--bool", "--default", "false", "--get", KEY) == "true"


def configure(reg, on):
    git(reg.root, "config", "--local", KEY, "true" if on else "false")
    return {"enabled": enabled(reg), "scope": "clone", "root": str(reg.root)}


def work(reg, args, acquire):
    if not enabled(reg):
        raise Refused("chat workspaces are off for this clone; the user can run twiggle enable")
    if os.getenv("TWIGGLE_SESSION"):
        raise Refused("already launched by Twiggle; check the existing session")
    with reg.locked(read_only=True):
        if reg.root != reg.primary:
            raise Refused("use the existing task checkout; work starts only from the primary checkout")
    args.owner = f"{args.host}:{secrets.token_hex(4)}"
    return acquire(reg, args)


def locations():
    home = Path.home()
    claude = Path(os.getenv("CLAUDE_CONFIG_DIR") or home / ".claude")
    codex = Path(os.getenv("CODEX_HOME") or home / ".codex")
    opencode = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config") / "opencode"
    links = [claude / "skills/twiggle", home / ".agents/skills/twiggle"]
    override = codex / "AGENTS.override.md"
    rules = [claude / "CLAUDE.md", override if override.is_file() and override.stat().st_size else codex / "AGENTS.md"]
    # OpenCode reads Claude's file by default. Creating a new AGENTS.md
    # would shadow the user's other Claude instructions.
    if (opencode / "AGENTS.md").exists():
        rules.append(opencode / "AGENTS.md")
    return links, rules


def instruction(path):
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise Refused(f"expected a regular personal instruction file: {path}")
    original = path.read_bytes() if path.exists() else b""
    if (BEGIN in original or END in original) and (
            original.count(BEGIN) != 1 or original.count(END) != 1 or RULE not in original):
        raise Refused(f"Twiggle rule was edited; review the marked block in {path}")
    return original


def replace_rule(path, before, after):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(after)
            stream.flush()
            if instruction(path) != before:
                raise Refused(f"instructions changed during setup; retry: {path}")
            if path.exists():
                temp.chmod(path.stat().st_mode & 0o777)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def setup(*, check=False, remove=False):
    """Check every destination before changing any user files. Never replace another skill."""
    links, rules = locations()
    for path in links:
        if os.path.lexists(path) and path.resolve() != SKILL:
            raise Refused(f"another skill already exists at {path}; inspect it before setup")
    contents = {p: instruction(p) for p in rules}
    if not check:
        for path in links:
            if remove:
                if path.is_symlink() and path.resolve() == SKILL:
                    path.unlink()
            elif not path.exists():
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                path.symlink_to(SKILL, target_is_directory=True)
        for path, before in contents.items():
            after = before.replace(RULE, b"") if remove else before if RULE in before else before + RULE
            if after != before:
                replace_rule(path, before, after)
    return {**{str(p): p.is_dir() for p in links},
            **{str(p): RULE in instruction(p) for p in rules}}
