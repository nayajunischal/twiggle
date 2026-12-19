"""Record every step of the Twiggle walkthrough from a real run.

Installs Twiggle from GitHub into a disposable home folder, builds a copy of
examples/finch with one visible bug, and then runs each command the video
shows, in order, the way a person or a coding agent would. Agents appear
only through generic routes: the MCP server (driven by mcp_client.py, the
same JSON-RPC any MCP client sends) and plain CLI commands with an owner
label. No agent-specific setup runs.

    python3 launch-video/recording/walkthrough.py

Writes launch-video/public/walkthrough/: steps.json (command, output and
exit code of every step), screen captures of the picker, dashboard and
recovery prompt as JSON, and two browser screenshots.

DEMO_HOME (default /home/sam) is deleted and recreated. Commands run with a
clean environment, so no session variable from the calling agent leaks in.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REC = Path(__file__).resolve().parent
OUT = ROOT / "launch-video/public/walkthrough"
HOME = Path(os.environ.get("DEMO_HOME", "/home/sam"))
PYTE = os.environ.get("PYTE_PYTHON", sys.executable)
REPO_URL = "https://github.com/nayajunischal/twiggle.git"
COLS = 96

if HOME in (Path("/"), Path.home()) or str(HOME).startswith(str(ROOT)):
    sys.exit(f"Refusing DEMO_HOME={HOME}")
shutil.rmtree(HOME, ignore_errors=True)
shutil.rmtree(OUT, ignore_errors=True)
OUT.mkdir(parents=True)
(HOME / "Code").mkdir(parents=True)
(HOME / "bin").mkdir()
for tool in ("node", "npm", "npx"):  # Node, but no agent executables, on PATH.
    (HOME / "bin" / tool).symlink_to(shutil.which(tool))

ENV = {"HOME": str(HOME), "TERM": "xterm-256color", "LANG": "C.UTF-8", "COLUMNS": str(COLS),
       "PATH": f"{HOME}/.local/bin:{HOME}/bin:/usr/local/bin:/usr/bin:/bin"}
# Network settings only (proxy, certificates, Git transport), so clone and npm
# work in a sandbox. No agent session variable is passed.
NET = re.compile(r"(?i)^(https?_proxy|no_proxy|npm_config_\w*proxy|\w*_CA_\w*|SSL_CERT_FILE|NODE_EXTRA_CA_CERTS"
                 r"|GIT_SSL_CAINFO|GIT_CONFIG_\w+|GIT_ASKPASS|GH_TOKEN|GITHUB_TOKEN)$")
ENV.update({k: v for k, v in os.environ.items() if NET.match(k)})
FINCH = HOME / "Code/finch"
steps = {}


def sh(cmd, cwd=HOME, env=None, check=True):
    """Run a setup command that the video does not show."""
    res = subprocess.run(["bash", "-c", cmd], cwd=cwd, env={**ENV, **(env or {})},
                         capture_output=True, text=True)
    if check and res.returncode:
        sys.exit(f"setup failed: {cmd}\n{res.stdout}{res.stderr}")
    return res.stdout


def step(sid, cmd, cwd=FINCH, env=None, expect=0, display=None):
    """Run one shown command and keep exactly what a terminal would print."""
    res = subprocess.run(["bash", "-c", cmd], cwd=cwd, env={**ENV, **(env or {})},
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if expect is not None and res.returncode != expect:
        sys.exit(f"step {sid} exited {res.returncode}, expected {expect}:\n{res.stdout}")
    where = "~" + str(cwd)[len(str(HOME)):] if str(cwd).startswith(str(HOME)) else str(cwd)
    steps[sid] = {"cwd": where, "cmd": display or cmd, "out": res.stdout.rstrip("\n"), "code": res.returncode}
    return res.stdout


def field(text, key):
    return json.loads(text[text.index("{"):])[key]


class Screen:
    """A real terminal (tmux) for interactive screens: picker, dashboard, recovery."""

    def __init__(self, cwd, cols=COLS, rows=24):
        self.cols, self.rows = cols, rows
        subprocess.run(["tmux", "-L", "walk", "kill-server"], capture_output=True)
        env = ["env", "-i", *[f"{k}={v}" for k, v in ENV.items() if k != "COLUMNS"]]
        subprocess.run([*env, "tmux", "-L", "walk", "-f", "/dev/null", "new-session", "-d", "-s", "w",
                        "-x", str(cols), "-y", str(rows), f"cd '{cwd}' && PS1='$ ' exec bash --norc -i"],
                       check=True)
        time.sleep(0.6)

    def keys(self, *keys, wait=1.0):
        for key in keys:
            subprocess.run(["tmux", "-L", "walk", "send-keys", "-t", "w", key], check=True)
            time.sleep(wait)

    def type(self, text, wait=2.5):
        subprocess.run(["tmux", "-L", "walk", "send-keys", "-t", "w", "-l", text], check=True)
        self.keys("Enter", wait=wait)

    def shot(self, name):
        raw = subprocess.run(["tmux", "-L", "walk", "capture-pane", "-t", "w", "-p", "-e"],
                             capture_output=True, text=True, check=True).stdout
        ansi = OUT / f"{name}.ansi"
        ansi.write_text(raw)
        conv = subprocess.run([PYTE, "-I", str(REC / "ansi_to_json.py"), str(ansi), str(self.cols),
                               str(self.rows)], capture_output=True, text=True, check=True).stdout
        (OUT / f"{name}.json").write_text(conv)
        ansi.unlink()

    def close(self):
        subprocess.run(["tmux", "-L", "walk", "kill-server"], capture_output=True)


def mcp(script, name):
    """Drive `twiggle mcp` as an MCP client would; returns the logged calls."""
    plan = OUT / f".{name}-plan.json"
    plan.write_text(json.dumps(script))
    subprocess.run([sys.executable, "-I", str(REC / "mcp_client.py"), str(plan), str(OUT / f"{name}.json")],
                   cwd=FINCH, env=ENV, check=True)
    plan.unlink()
    return json.loads((OUT / f"{name}.json").read_text())


# Git identity for the person in the video.
sh('git config --global user.name "Sam Rivera" && git config --global user.email sam@finch.example'
   ' && git config --global init.defaultBranch main && git config --global advice.detachedHead false')

# ── 02 Install ─────────────────────────────────────────────────────────────
step("install.clone", f"git clone {REPO_URL} ~/.local/share/twiggle", cwd=HOME)
step("install.link", "mkdir -p ~/.local/bin\n"
     "ln -s ~/.local/share/twiggle/skills/twiggle/scripts/twiggle.py ~/.local/bin/twiggle", cwd=HOME)
step("install.path", 'export PATH="$HOME/.local/bin:$PATH"', cwd=HOME)
step("install.version", "twiggle --help | head -4", cwd=HOME)
scr = Screen(HOME)
scr.type("twiggle")
scr.shot("picker-home")
scr.keys("Escape")
scr.close()

# ── 03 Demo ────────────────────────────────────────────────────────────────
step("demo", "twiggle demo", cwd=HOME)

# Finch: a small coffee-order app with one visible bug (iced tickets show the
# hot cup) and Sam's unfinished rush-badge styling left uncommitted in main.
sh(f"git init -q '{FINCH}' && git -C '{ROOT}' archive HEAD:examples/finch | tar -x -C '{FINCH}'")
sh("sed -i 's/card.className = ticket.style.toLowerCase();/card.className = \"hot\";/' public/app.js"
   " && grep -q 'card.className = \"hot\";' public/app.js"
   " && printf '.env\\ndist/\\n' >> .gitignore && git add . && git commit -qm 'Order rail with ticket cups'",
   cwd=FINCH)
css = FINCH / "public/style.css"
old = "article b { color: var(--accent); font-weight: bold; }"
assert old in css.read_text()
css.write_text(css.read_text().replace(old, old + "\narticle.rush { outline: 3px solid var(--accent); }"))

# ── 05 Enable ──────────────────────────────────────────────────────────────
step("enable", "twiggle enable")
step("status.empty", "twiggle status")

# ── 06 First task: an agent that runs shell commands ───────────────────────
step("main.status", "git status --short")
A1 = {"OWNER": "agent:chat-1"}
out = step("a1.acquire", 'twiggle acquire task/iced-cup --owner agent:chat-1 --task "fix the iced cup icon"')
L1, W1 = field(out, "lease"), field(out, "path")
E1 = {**A1, "LEASE": L1}
step("a1.deps", "twiggle deps $LEASE", env=E1)
sh("sed -i 's/card.className = \"hot\";/card.className = ticket.style.toLowerCase();/' public/app.js", cwd=W1)
step("a1.diff", "git diff -U1", cwd=W1)
step("a1.test", "twiggle run $LEASE -- npm test", env=E1)
step("a1.commit", 'git commit -qam "Show the iced cup on iced tickets" && git log --oneline -1', cwd=W1)
step("main.status.after", "git status --short")

# ── 07 Parallel: an MCP agent and a second shell agent ─────────────────────
m = mcp([{"tool": "twiggle_acquire", "arguments": {"branch": "task/order-history",
                                                    "task": "add an order history page"}},
         {"tool": "twiggle_run", "arguments": {"receipt": "$receipt:task/order-history",
                                               "command": ["npm", "ci", "--ignore-scripts"], "prepare": True}},
         {"tool": "twiggle_run", "arguments": {"receipt": "$receipt:task/order-history",
                                               "command": ["npm", "test"]}},
         {"tool": "twiggle_list", "arguments": {}}], "mcp-parallel")
assert not any(c["error"] for c in m["calls"]), m
out = step("a3.acquire", "twiggle acquire task/setup-docs --owner agent:chat-3 --cold")
L3 = field(out, "lease")
step("status.three", "twiggle status")

# ── 08 Watch ───────────────────────────────────────────────────────────────
scr = Screen(FINCH)
scr.type("twiggle")
scr.shot("picker-project")
scr.keys("Escape")
scr.type("twiggle ui", wait=2.5)
scr.keys("1", wait=1.2)
scr.shot("ui-worktrees")
scr.keys("Down", wait=0.6)
scr.keys("Enter", wait=1.2)
scr.shot("ui-details")
scr.keys("Escape", "2", wait=1.2)
scr.shot("ui-activity")
scr.keys("q")
scr.close()

# ── 09 Preview ─────────────────────────────────────────────────────────────
live_log = OUT / ".live.log"
live = subprocess.Popen(["bash", "-c", "twiggle run --live $LEASE -- npm start"], cwd=FINCH,
                        env={**ENV, **E1}, stdout=open(live_log, "w"), stderr=subprocess.STDOUT)
for _ in range(100):
    if re.search(r"http://127\.0\.0\.1:\d+", live_log.read_text()):
        break
    time.sleep(0.2)
task_url = re.search(r"http://127\.0\.0\.1:\d+", live_log.read_text()).group(0)
time.sleep(0.5)
steps["a1.live"] = {"cwd": "~/Code/finch", "cmd": "twiggle run --live $LEASE -- npm start",
                    "out": live_log.read_text().rstrip("\n"), "code": None}
step("status.live", "twiggle status | head -7")
# The bug in main, for comparison: a plain server in the primary checkout.
sh("npm ci --ignore-scripts --silent", cwd=FINCH)
main_log = OUT / ".main.log"
main = subprocess.Popen(["bash", "-c", "PORT=0 FINCH_DB=:memory: exec node server.js"], cwd=FINCH, env=ENV,
                        stdout=open(main_log, "w"), stderr=subprocess.STDOUT)
for _ in range(100):
    if re.search(r"http://127\.0\.0\.1:\d+", main_log.read_text()):
        break
    time.sleep(0.2)
main_url = re.search(r"http://127\.0\.0\.1:\d+", main_log.read_text()).group(0)
subprocess.run(["node", str(REC / "browser.mjs"), main_url, str(OUT / "finch-main.png"),
                task_url, str(OUT / "finch-task.png")], check=True)
main.terminate()
main.wait()
shutil.rmtree(FINCH / "node_modules")
step("a1.stop", "twiggle stop $LEASE", env=E1)
live.wait(timeout=30)
live_log.unlink()
main_log.unlink()

# ── 10 Finish and review ───────────────────────────────────────────────────
step("a1.release", "twiggle release $LEASE", env=E1)
step("review.log", "git log --oneline main..task/iced-cup")
step("review.merge", "git merge --ff-only task/iced-cup")
step("status.released", "twiggle status | head -8")

# ── 11 Reuse ───────────────────────────────────────────────────────────────
out = step("a4.acquire", 'twiggle acquire task/rush-badge --owner agent:chat-4 --task "style rush tickets"')
L4, W4 = field(out, "lease"), field(out, "path")
E4 = {"LEASE": L4}
step("a4.deps", "twiggle deps $LEASE", env=E4)
step("prewarm", "twiggle prewarm --count 2")

# ── 12 Services and routes ─────────────────────────────────────────────────
step("a4.services", "twiggle run --live --services postgres,redis $LEASE -- sh -c '\n"
     '  psql "$TWIGGLE_POSTGRES_URL" -Atc "select current_user, current_database()"\n'
     '  redis-cli -u "$TWIGGLE_REDIS_URL/0" set "$TWIGGLE_NAMESPACE:hello" world 2>/dev/null\'', env=E4)
step("routes.set", "twiggle routes set local PORT=port FINCH_DB=sqlite")

# ── 13 .env backups and build outputs ──────────────────────────────────────
sh("printf 'PAYMENTS_KEY=test_only\\n' > .env && mkdir -p dist && cp -r public/. dist/", cwd=W4)
step("env.release.refused", "twiggle release $LEASE", env=E4, expect=1)
step("env.set", "twiggle sensitive set .env")
step("env.release", "twiggle release $LEASE", env=E4)
step("env.list", "twiggle sensitive list")
step("outputs.list", "twiggle outputs list")

# ── 15 Capacity ────────────────────────────────────────────────────────────
step("capacity", "git config twiggle.poolLimit 12\ngit config twiggle.liveLimit 4\ntwiggle status | head -1")

# ── 16 Recovery and cleanup ────────────────────────────────────────────────
owner = next(r["owner"] for r in json.loads(sh("twiggle status --json", cwd=FINCH))["worktrees"]
             if r.get("branch") == "task/order-history")
scr = Screen(FINCH, cols=112, rows=16)
scr.type("twiggle recover task/order-history", wait=3)
scr.shot("recover-ask")
scr.type(owner, wait=3)
scr.shot("recover-done")
scr.close()
step("gc", "twiggle gc")
step("disable", "twiggle disable")

(OUT / "steps.json").write_text(json.dumps(steps, indent=1, ensure_ascii=False))
print(f"Recorded {len(steps)} steps to {OUT}")
