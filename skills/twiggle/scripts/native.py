"""Opt-in host callbacks. Verify a launch, never infer release from a host event."""

import json
import re
import shlex
import sys
import time
from pathlib import Path

from discovery import Refused
from integration import capture_private, child_policy, session_value
from registry import Registry, Sealed

EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "Stop", "Interrupt", "SessionEnd")
OPEN_CODE_EVENTS = ("UserPromptSubmit", "PreToolUse", "PluginUnload")
SCRIPT = Path(__file__).resolve()


def configure(host, env):
    """Scope registration to this process; host trust settings still apply."""
    if host == "opencode":
        config = json.loads(env.get("OPENCODE_CONFIG_CONTENT", "{}"))
        if not isinstance(config, dict) or not isinstance(config.get("plugins", []), list):
            raise Refused("expected JSON object and plugins list in OPENCODE_CONFIG_CONTENT")
        config.setdefault("plugins", []).append({
            "package": str(SCRIPT.with_name("opencode")),
            "options": {"python": sys.executable},
        })
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
        # The shared server may have another launcher environment.
        return ["--standalone"]
    command = shlex.join([sys.executable, "-EBS", str(SCRIPT), host])
    handler = {"type": "command", "command": command, "timeout": 3}
    if host == "claude":
        hooks = {name: [{"hooks": [handler]}] for name in EVENTS}
        return ["--settings", json.dumps({"hooks": hooks})]
    if host == "codex":
        args = []
        for name in EVENTS:
            definition = '{type="command",command=' + json.dumps(command, ensure_ascii=False) + ',timeout=3}'
            args.extend(["-c", f"hooks.{name}=[{{hooks=[{definition}]}}]"])
        return args
    raise Refused("desktop windows do not inherit scoped hooks")


def observe(host, payload):
    # No transcript, prompt, arguments, model output or tool results enter the registry.
    if not isinstance(payload, dict):
        raise Refused("invalid event")
    event = payload.get("hook_event_name")
    session = payload.get("session_id")
    directory = payload.get("cwd")
    events = OPEN_CODE_EVENTS if host == "opencode" else EVENTS
    if event not in events or not isinstance(session, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]{7,127}", session):
        raise Refused("invalid event or host session")
    if not isinstance(directory, str) or not Path(directory).is_absolute():
        raise Refused("missing event directory")
    ticket = session_value("TWIGGLE_SESSION")
    nonce = session_value("TWIGGLE_ATTACHMENT")
    if not ticket or not nonce:
        raise Refused("missing attachment")
    reg = Registry(directory)
    if not reg.file.is_file():
        raise Refused("unmanaged workspace")
    with reg.locked():
        for key, slot in reg.slots.items():
            agent = slot.get("agent", {})
            native = agent.get("native", {})
            if agent.get("ticket") != ticket or native.get("nonce") != nonce:
                continue
            if (host != agent["host"] or agent["state"] != "attached" or not reg.host_busy(key)
                    or reg.root != Path(slot["path"]) or not Path(directory).resolve().is_relative_to(reg.root)):
                raise Refused("inactive host or mismatched workspace")
            reg.find_lease(Sealed(slot["lease"]))
            if not native["events"]:
                first = "UserPromptSubmit" if host == "opencode" else "SessionStart"
                if event != first:
                    raise Refused("no matching native startup event")
            if native.get("session") not in (None, session):
                raise Refused("different conversation")
            native["session"] = session
            counts = native["events"]
            counts[event] = counts.get(event, 0) + 1
            slot["updated"] = int(time.time())
            reg.save()
            return
        raise Refused("stale attachment")


def main():
    # Both command hook protocols understand exit 2 for prompt/tool rejection.
    # SessionStart and shutdown events are advisory in the host.
    try:
        capture_private()
        child_policy()
        observe(sys.argv[1], json.load(sys.stdin))
    except (Refused, ValueError, OSError, KeyError, IndexError):
        print("Twiggle could not verify this session and worktree. Stop and check the lease.",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
