"""Personal skill discovery and clone-local opt-in for an already open agent."""

import fcntl
import hmac
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

from agents import HOSTS
from discovery import Refused, default_branch, git, last_fetch, left_out, uncommitted
from outcome import Partial
from registry import Sealed, seal

SKILL = Path(__file__).resolve().parents[1]
KEY = "twiggle.enabled"
SESSION_VARS = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID",
                "codex-app": "CODEX_THREAD_ID", "opencode": "OPENCODE_SESSION_ID",
                # Set only by `twiggle mcp` for its own child commands: a private per-clone key.
                "mcp": "TWIGGLE_MCP_IDENTITY"}
WORK_HOSTS = (*HOSTS, "mcp")
# Private chat identities, launcher handles and MCP controls are taken
# out of the environment once at startup, so project commands, Git hooks,
# setup scripts and previews never inherit them.
PRIVATE_VARS = {*SESSION_VARS.values(), "TWIGGLE_MCP_LEASE", "TWIGGLE_MCP_HOLD",
                "TWIGGLE_MCP_TIMEOUT", "TWIGGLE_SESSION", "TWIGGLE_ATTACHMENT", "TWIGGLE_CLI"}
BASE_ENV = {"HOME", "PATH", "USER", "LOGNAME", "SHELL", "TMPDIR", "TEMP", "TMP", "TERM",
            "LANG", "LC_ALL", "LC_CTYPE", "LC_MESSAGES", "TZ", "NO_COLOR",
            "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME",
            "CLAUDE_CONFIG_DIR", "CODEX_HOME"}
_private = {}


def host_secret(name):
    upper = name.upper()
    return upper == "OPENCODE_CONFIG_CONTENT" or (
        upper.startswith(("CLAUDE_", "CODEX_", "OPENCODE_", "OPENAI_", "ANTHROPIC_"))
        and any(word in upper for word in ("TOKEN", "KEY", "SECRET", "AUTH", "PASSWORD", "CREDENTIAL"))
    )


def child_policy(*, restricted=False, extra=(), launching=False):
    """Filter once before discovery, including children without an explicit env."""
    if extra and not restricted:
        raise Refused("--pass-env requires --restricted-env")
    for name in extra:
        if (not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)
                or name.upper().startswith("TWIGGLE_") or name in PRIVATE_VARS or host_secret(name)):
            raise Refused("--pass-env expects a project variable name, without a value or host credentials")
    allowed = BASE_ENV.union(extra)
    host_env = {}
    for name in list(os.environ):
        if host_secret(name):
            value = os.environ.pop(name)
            if not restricted and launching:
                host_env[name] = value
        elif restricted and name not in allowed:
            del os.environ[name]
    return host_env


def capture_private():
    for name in PRIVATE_VARS:
        value = os.environ.pop(name, None)
        if value is not None:
            _private[name] = value


def session_value(name):
    return _private.get(name) if name in PRIVATE_VARS else os.getenv(name)


def in_chat():
    """Whether an agent chat, launched session or MCP server runs this command."""
    return any(session_value(name) for name in (*SESSION_VARS.values(), "TWIGGLE_SESSION"))


def preset_lease():
    """The lease `twiggle mcp` chose in advance, so it knows the receipt even if
    the reservation outlives its timeout."""
    value = _private.get("TWIGGLE_MCP_LEASE")
    if value is None:
        return None
    if not re.fullmatch(r"[0-9a-f]{32}", value):
        raise Refused("invalid preset lease")
    return value


BEGIN = b"<!-- twiggle:begin -->"
END = b"<!-- twiggle:end -->"
# Keep the previous bytes intact: only an unedited block is safe to upgrade.
PREVIOUS_RULE = b"""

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
RULE = b"""

<!-- twiggle:begin -->
## Twiggle (opted-in Git clones only)

For Git edits, tests, previews and follow-ups (including "commit it" or "we're done"),
check `git config --local --bool --default false --get twiggle.enabled`.
If true, load the `twiggle` skill without waiting for the user to mention it.
Stay in this chat. Never nest a host worktree or take over another writer's task.
Check `twiggle current` and verify this chat's lease before continuing.
Only for a new independent task from the primary, use `twiggle work HOST task/short-name --compact`.
Edit and test only in the verified workspace. Keep handles private. Stop if blocked.
At task completion, release this chat's clean, saved, idle `work` lease with `twiggle release LEASE`.
Keep drafts, ongoing tasks and needed previews reserved. Never commit or discard just to release.
Report released or retained and why. A read-only question needs no allocation or cleanup.
Never enable a clone unless asked.
<!-- twiggle:end -->
"""


# Opt-in Claude Code allow rules: read-only checks and lease bookkeeping only.
# Never `run`, `recover`, `gc`, `setup` or `enable`: those run project code or change state broadly.
CLAUDE_RULES = (
    "Bash(git config --local --bool --default false --get twiggle.enabled)",
    "Bash(twiggle current:*)",
    "Bash(twiggle work:*)",
    "Bash(twiggle check:*)",
    "Bash(twiggle release:*)",
    "Bash(twiggle status:*)",
    "Bash(twiggle doctor:*)",
    "Bash(twiggle preflight:*)",
    "Bash(twiggle help:*)",
)


def enabled(reg):
    return git(reg.root, "config", "--local", "--bool", "--default", "false", "--get", KEY) == "true"


def configure(reg, on):
    if on and (reason := reg.unsupported()):
        raise Refused(f"{reason}; twiggle was not enabled")
    git(reg.root, "config", "--local", KEY, "true" if on else "false")
    return {"enabled": enabled(reg), "scope": "clone", "root": str(reg.root)}


def identity(host=None):
    """Only use one unambiguous, host-supplied chat ID. Never infer from cwd or PID."""
    sources = {name for name in SESSION_VARS.values() if session_value(name)}
    if len(sources) != 1 or session_value("TWIGGLE_SESSION"):
        return None
    name = sources.pop()
    if host and SESSION_VARS[host] != name:
        return None
    value = session_value(name)
    pattern = {"OPENCODE_SESSION_ID": r"ses_[a-zA-Z0-9_-]{16,128}",
               "TWIGGLE_MCP_IDENTITY": r"[0-9a-f]{64}"}.get(
        name, r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
    if re.fullmatch(pattern, value):
        return f"{name}:{value}".encode()
    return None


VERIFIER = "v2:"


def _mac(session, domain, token):
    """Keyed by the chat's private identity, in a separate domain per use."""
    return hmac.digest(session, domain + b"\0" + token.encode(), "sha256").hex()


def binding(token, session):
    """The verifier the registry stores for a chat reservation. `token` is the
    lease as stored (sealed), so it is unlinkable across reservations and
    invalid for an older CLI that reuses the slot with stale fields. It is
    derived apart from the receipt: reading the registry gives no receipt."""
    return VERIFIER + _mac(session, b"twiggle chat verifier v2", token)


def legacy_binding(token, session):
    """Reservations made before verifier v2 stored the receipt's own digest;
    they keep working until released."""
    return hmac.digest(token.encode(), session, "sha256").hex()


def binds(slot, session):
    stored = slot["chat"]
    expected = (binding(slot["lease"], session) if stored.startswith(VERIFIER)
                else legacy_binding(slot["lease"], session))
    return secrets.compare_digest(stored.encode(), expected.encode())


def bound_slots(reg, session):
    """Under the registry lock, include pending reservations in duplicate checks."""
    if not session:
        return []
    return [(key, slot) for key, slot in reg.slots.items() if slot.get("lease") and slot.get("source") == "work"
            and isinstance(slot.get("chat"), str) and slot["chat"] and not slot.get("agent")
            and not slot.get("borrowed") and binds(slot, session)]


def handle(token, session, *, legacy=False):
    digest = (legacy_binding(token, session) if legacy
              else _mac(session, b"twiggle chat receipt v2", token))
    return "@chat-" + digest[:24]


def slot_handle(slot, session):
    return handle(slot["lease"], session, legacy=not slot["chat"].startswith(VERIFIER))


def verify_binding(reg, key, slot):
    if reg.find_lease(Sealed(slot["lease"]))[0] != key:
        raise Refused("chat reservation mismatch")


RECEIPTS = ("twiggle", "current", "--all")  # What a chat holds, with a fresh handle for each.


def current(reg, branch=None, *, list_all=False):
    session = identity()
    with reg.locked(read_only=True):
        matches = bound_slots(reg, session)
        if branch is not None:
            matches = [(key, slot) for key, slot in matches if slot["branch"] == branch]
            if not matches:
                raise Refused("no matching reservation in this chat; check twiggle current --all",
                              code="no_reservation", then=RECEIPTS)
        if not list_all and len(matches) > 1:
            raise Refused("multiple chat reservations; use twiggle current --all or twiggle current BRANCH",
                          code="several_reservations", then=RECEIPTS)
        receipts = []
        for key, slot in matches:
            verify_binding(reg, key, slot)
            receipts.append({"lease": slot_handle(slot, session), "id": key, "branch": slot["branch"],
                             "path": slot["path"], "base": slot["base"], "running": reg.busy(key)})
        if list_all:
            return {"session_available": bool(session), "reservations": receipts}
        return receipts[0] if receipts else {"lease": None, "session_available": bool(session)}


def resolve_chat(reg, name):
    session = identity()
    with reg.locked(read_only=True):
        matches = [(key, slot) for key, slot in bound_slots(reg, session)
                   if secrets.compare_digest(os.fsencode(name), slot_handle(slot, session).encode())]
        if len(matches) == 1:
            key, slot = matches[0]
            verify_binding(reg, key, slot)
            return Sealed(slot["lease"])
    raise Refused("expired or different chat handle; check twiggle current in the original chat",
                  code="unknown_lease", then=RECEIPTS)


def own_reservation(reg, args, check):
    """This chat's own reservation of the branch, verified again, or None.

    Lets a chat repeat `work` after losing the receipt. Not for MCP, where
    every client of a clone shares one identity: there, the same branch can
    be another client's task."""
    if args.host == "mcp" or not args.chat_identity:
        return None
    with reg.locked(read_only=True):
        found = [(key, slot) for key, slot in bound_slots(reg, args.chat_identity) if slot["branch"] == args.branch]
        if not found:
            return None
        (key, slot), = found
        if slot.get("pending"):
            raise reg.unfinished(key, slot)
        verify_binding(reg, key, slot)
        receipt = {"lease": slot_handle(slot, args.chat_identity), "id": key, "branch": slot["branch"],
                   "path": slot["path"], "base": slot["base"], "action": "existing"}
        if args.base is not None and reg.resolved != slot["base"]:
            receipt["base_note"] = "this task already started from the base above; --base was not applied"
        if args.compact or args.parallel:
            return {**receipt, "running": reg.busy(key)}
        return {**check(reg, Sealed(slot["lease"])), **receipt}


def work(reg, args, acquire, check):
    if not enabled(reg):
        raise Refused("chat workspaces are off for this clone; the user can run twiggle enable",
                      code="not_enabled", ask_user=("twiggle", "enable"))
    if session_value("TWIGGLE_SESSION"):
        raise Refused("already launched by Twiggle; check the existing session", code="launched_session")
    args.chat_identity = identity(args.host)
    if existing := own_reservation(reg, args, check):
        return existing
    with reg.locked(read_only=True):
        if reason := reg.unsupported():
            raise Refused(f"{reason}; the user can run twiggle disable", code="not_primary",
                          ask_user=("twiggle", "disable"))
        if reg.root != reg.primary:
            raise Refused("use the existing task checkout; work starts only from the primary checkout",
                          code="not_primary", then=RECEIPTS)
    args.owner = f"{args.host}:{secrets.token_hex(4)}"
    if args.parallel and not args.chat_identity:
        raise Refused("--parallel requires a single valid session ID for the selected host in the original chat",
                      code="no_chat_identity")
    chosen, notes = {"base_ref": args.base}, [uncommitted(reg.root)]
    if args.base is None:
        # The checkout can be on another task's branch, whose commits don't belong in this one.
        reg.resolved, chosen["base_ref"] = default_branch(reg.root)
        notes = [left_out(reg.root, reg.resolved), *notes, last_fetch(reg.home.parent)]
    if any(notes):
        chosen["base_note"] = ". ".join(filter(None, notes))
    result = acquire(reg, args)
    if not (args.compact or args.parallel):
        return {**result, **chosen}
    token = result["lease"]
    receipt = {"lease": handle(seal(token), args.chat_identity) if args.chat_identity else token,
               "id": result["id"], "branch": result["branch"], "path": result["path"],
               "base": result["base"], **chosen, "action": result["action"],
               **{name: result[name] for name in ("copied", "not_copied") if name in result}}
    if args.explain:
        receipt["selection"] = result["selection"]
    return receipt


def recover(reg, branch, release, recover_interrupted):
    """Human fallback for an abandoned work reservation, including pre-binding
    versions, and for a slot nobody can use because a change to it was cut
    short or its folder is gone."""
    if (not sys.stdin.isatty() or not sys.stderr.isatty() or session_value("TWIGGLE_SESSION")
            or any(session_value(name) for name in SESSION_VARS.values())):
        raise Refused("recovery requires a separate interactive terminal outside the agent")
    if not shutil.which("lsof"):
        raise Refused("recovery requires lsof for listener checks")
    with reg.locked(read_only=True):
        if reg.root != reg.primary:
            raise Refused("run recovery from the primary checkout")
        candidates = [(key, slot) for key, slot in reg.slots.items() if (slot.get("lease") or slot.get("pending"))
                      and (branch is None or branch in (slot.get("branch"), key))]
        if len(candidates) != 1:
            raise Refused("expected one reservation; inspect status and specify twiggle recover BRANCH")
        key, slot = candidates[0]
        stuck = reg.recoverable(key, slot)
        if slot.get("pending") and not stuck:
            raise reg.unfinished(key, slot)
        if not (stuck or releasable(slot)):
            raise Refused("recovery is only for chat reservations created by work")
        holds = reg.holds(key)
        unresolved = [stem for stem, state in holds.items() if state == "unresolved"]
        if ((not stuck and reg.find_lease(Sealed(slot["lease"]))[0] != key) or reg.host_busy(key)
                or reg.held(reg.command_lock(key)) or len(unresolved) != len(holds)):
            raise Refused("reservation mismatch or workspace still busy")
        label, answer = ("owner", slot["owner"]) if slot.get("owner") else ("ID", key)
        print(f"Checkout: {slot['path']!a}\nBranch:   {(slot.get('branch') or '-')!a}\n{label.capitalize() + ':':<9} {answer}",
              file=sys.stderr)
        if stuck:
            print("State:    " + (f"interrupted {slot['pending']}" if slot.get("pending") else "folder is missing"),
                  file=sys.stderr)
        if unresolved:
            print("Warning:  the output relay of an earlier MCP command stopped unexpectedly, so Twiggle "
                  "cannot tell whether a process it started still runs here. Check before confirming.",
                  file=sys.stderr)
    # Do not hold the registry lock across human input. Reuse only the exact
    # entry just validated, even if someone reassigns the slot while we wait.
    print(f"After closing the chat and all writers, type the {label} above to {'recover' if stuck else 'release'} "
          "(Enter cancels): ", end="", file=sys.stderr, flush=True)
    try:
        confirmed = sys.stdin.readline().rstrip("\r\n")
    except KeyboardInterrupt:
        confirmed = ""
    if confirmed != answer:
        raise Refused("recovery cancelled")
    if unresolved:
        with reg.locked(read_only=True):
            if reg.slots.get(key) != slot:
                raise Refused("reservation changed during recovery")
            reg.clear_unresolved(key)
    if not stuck:
        return release(reg, Sealed(slot["lease"]))
    state = recover_interrupted(reg, key, slot)
    if state == "reserved" and releasable(slot):
        try:
            return release(reg, Sealed(slot["lease"]))
        except Refused as error:
            raise Partial(error, "the interrupted release was undone, and the reservation works again") from error
    result = {"action": "recovered", "id": key, "branch": slot.get("branch"), "workspace": state}
    if state == "reserved":
        result["next"] = "The reservation works again. Its holder can continue or release it."
    elif slot.get("borrowed"):
        was = slot.get("original_branch") or slot.get("original_head")
        result.update(path=slot["path"], next="Twiggle no longer manages this checkout and left it as it is."
                                              + (f" It was at {was} before." if was else ""))
    elif state == "kept":
        result.update(path=slot["path"], next="Twiggle no longer manages this folder and left it as it is. Save what "
                                              "you need from it, then remove it with git worktree remove.")
    elif not slot.get("pending"):
        result["next"] = "The branch is unchanged. Run git worktree prune to make Git forget the missing folder."
    return result


def releasable(slot):
    """Older work entries have no chat field. Only admit the original work
    owner format; a matching label alone is never release authorization."""
    host, _, suffix = (slot.get("owner") or "").partition(":")
    return bool(slot.get("source", "work") == "work" and not slot.get("agent") and not slot.get("borrowed")
                and host in WORK_HOSTS and re.fullmatch(r"[0-9a-f]{8}", suffix))


def has_codex(folder):
    """The CLI and the desktop app share this folder and create it themselves."""
    return bool(os.getenv("CODEX_HOME") or os.path.lexists(folder) or shutil.which("codex"))


def without_rule(content):
    """The text around the rule, whichever version it is. A formatter may have
    trimmed the blank lines Twiggle put before it."""
    for block in (RULE, PREVIOUS_RULE, RULE.strip() + b"\n", PREVIOUS_RULE.strip() + b"\n",
                  RULE.strip(), PREVIOUS_RULE.strip()):
        before, found, after = content.partition(block)
        if found:  # instruction() allows one.
            joined = before and after and not before.endswith(b"\n") and not after.startswith((b"\n", b"\r"))
            return before + (b"\n" if joined else b"") + after
    return content


def locations(remove=False):
    home = Path.home()
    claude = Path(os.getenv("CLAUDE_CONFIG_DIR") or home / ".claude")
    codex = Path(os.getenv("CODEX_HOME") or home / ".codex")
    opencode = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config") / "opencode"
    links = [claude / "skills/twiggle", home / ".agents/skills/twiggle"]
    override = codex / "AGENTS.override.md"
    rules = [claude / "CLAUDE.md"]
    if has_codex(codex):
        used = override if override.is_file() and override.stat().st_size else codex / "AGENTS.md"
        rules.append(used)
        # Codex reads only one of them, but setup may have run before the other existed.
        rules += [path for path in (override, codex / "AGENTS.md")
                  if remove and path != used and path.is_file() and BEGIN in path.read_bytes()]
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
            original.count(BEGIN) != 1 or original.count(END) != 1
            or not any(rule.strip() in original for rule in (RULE, PREVIOUS_RULE))):
        raise Refused(f"Twiggle rule was edited; review the marked block in {path}")
    return original


def replace_rule(path, before, after, *, read=instruction):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(after)
            stream.flush()
            if read(path) != before:
                raise Refused(f"instructions changed during setup; retry: {path}")
            if path.exists():
                temp.chmod(path.stat().st_mode & 0o777)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def claude_settings():
    return Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"


def permission_state():
    base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    return base / "twiggle" / "claude-permissions.json"


def read_settings(path):
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise Refused(f"expected a regular Claude Code settings file: {path}")
    original = path.read_bytes() if path.exists() else b""
    try:
        data = json.loads(original) if original.strip() else {}
    except ValueError as error:
        raise Refused(f"Claude Code settings are not valid JSON; fix {path} first") from error
    # Validate each level before reading the next one.
    permissions = data.get("permissions", {}) if isinstance(data, dict) else None
    allow = permissions.get("allow", []) if isinstance(permissions, dict) else None
    if not isinstance(allow, list) or not all(isinstance(rule, str) for rule in allow):
        raise Refused(f"unexpected permissions layout in {path}; review it first")
    return original, data


def profile(settings):
    return os.path.realpath(settings)


def load_state():
    """{canonical settings path: rules Twiggle added there}, one entry per Claude profile."""
    path = permission_state()
    try:
        state = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Refused(f"unreadable Twiggle permission record: {path}") from error
    if isinstance(state, dict) and isinstance(state.get("settings"), str):  # Single-profile record.
        state = {"profiles": {profile(state["settings"]): state.get("added", [])}}
    profiles = state.get("profiles") if isinstance(state, dict) else None
    if not isinstance(profiles, dict):
        raise Refused(f"unexpected Twiggle permission record: {path}")
    return {key: [rule for rule in rules if rule in CLAUDE_RULES]
            for key, rules in profiles.items() if isinstance(rules, list)}


def read_state(settings):
    """Rules Twiggle itself added to this settings file, and nothing else."""
    return load_state().get(profile(settings), [])


def write_state(settings, added):
    """Change only this profile's entry; other profiles keep theirs."""
    path = permission_state()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        profiles = load_state()
        profiles.pop(profile(settings), None)
        if added:
            profiles[profile(settings)] = added
        if not profiles:
            path.unlink(missing_ok=True)
            return
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as stream:
            json.dump({"profiles": profiles}, stream)
        os.replace(stream.name, path)


def write_settings(path, original, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            try:
                text = json.dumps(data, indent=2, ensure_ascii=False).encode()  # Accents stay readable.
            except UnicodeEncodeError:
                text = json.dumps(data, indent=2).encode()  # Half a surrogate pair exists only as an escape.
            stream.write(text + b"\n")
            stream.flush()
            if read_settings(path)[0] != original:
                raise Refused(f"settings changed during setup; retry: {path}")
            temp.chmod(path.stat().st_mode & 0o777 if path.exists() else 0o600)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def permissions(*, check=False, remove=False):
    """Add Twiggle's exact allow rules, or remove only the ones it added.
    Returns (settings path, complete, opted in)."""
    path = claude_settings()
    original, data = read_settings(path)
    allow = data.get("permissions", {}).get("allow", [])
    added = read_state(path)
    if not check:
        if remove:
            updated = [rule for rule in allow if rule not in added]
            added = []
        else:
            new = [rule for rule in CLAUDE_RULES if rule not in allow]
            added = [rule for rule in CLAUDE_RULES if rule in set(added) | set(new)]
            updated = allow + new
            write_state(path, added)  # Record intent first; removal tolerates absent rules.
        if updated != allow:
            data.setdefault("permissions", {})["allow"] = updated
            write_settings(path, original, data)
            allow = updated
        if remove:
            write_state(path, added)
    opted_in = bool(read_state(path))
    return str(path), all(rule in allow for rule in CLAUDE_RULES), opted_in


def setup(*, check=False, remove=False, allow=False):
    """Check every destination before changing any user files. Never replace another skill."""
    links, rules = locations(remove)
    if allow:
        read_settings(claude_settings())  # Refuse malformed settings before touching anything.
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
            after = before.replace(PREVIOUS_RULE.strip(), RULE.strip())
            if remove:
                after = without_rule(after)
            elif RULE.strip() not in after:
                after += RULE
            if after != before:
                replace_rule(path, before, after)
    result = {str(p): p.is_dir() for p in links}
    for path in rules:
        content = instruction(path)
        result[str(path)] = None if PREVIOUS_RULE.strip() in content else RULE.strip() in content
    try:
        settings, complete, opted_in = permissions(check=check or not (allow or remove), remove=remove)
    except Refused as error:
        # Settings the user never opted into are not Twiggle's concern. Once
        # it has added rules, never report success it could not confirm.
        if allow or os.path.lexists(permission_state()):
            done = "Skill links and instructions were updated, but " if not check and remove else ""
            raise Refused(f"{done}Claude Code permissions could not be "
                          f"{'removed' if remove and not check else 'checked'}: {error}") from error
    else:
        # Report Claude Code permissions only once the user has opted in.
        if allow or opted_in:
            result[settings] = complete
    return result
