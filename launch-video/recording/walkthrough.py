"""Record every command in the Twiggle product demo from a real run.

Builds a copy of examples/finch with three independent bugs and Sam's
unfinished feature, then runs each command the video shows, in order: the
manual fix, a bare `git worktree`, and Twiggle installed and used by coding
agents, the way a person or an agent would. Agents appear
only through generic routes: the MCP server (driven by mcp_client.py, the
same JSON-RPC any MCP client sends) and plain CLI commands with an owner
label. No agent-specific setup runs.

    python3 launch-video/recording/walkthrough.py

Writes launch-video/public/walkthrough/: steps.json (command, output and
exit code of every step), MCP sessions, screen captures of the dashboard and
recovery prompt as JSON, and browser screenshots.

DEMO_HOME (default /home/sam) is deleted and recreated. Commands run with a
clean environment, so no session variable from the calling agent leaks in.
"""
import json
import os
import re
import shutil
import signal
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


RECEIPTS = HOME / ".mcp-receipts.json"  # The client's own memory, outside the project.


def mcp(script, name):
    """Drive `twiggle mcp` as an MCP client would; returns the logged calls."""
    plan = OUT / f".{name}-plan.json"
    plan.write_text(json.dumps(script))
    subprocess.run([sys.executable, "-I", str(REC / "mcp_client.py"), str(plan), str(OUT / f"{name}.json"),
                    str(RECEIPTS)], cwd=FINCH, env=ENV, check=True)
    plan.unlink()
    return json.loads((OUT / f"{name}.json").read_text())


def finch_url(log):
    for _ in range(100):
        m = re.search(r"http://127\.0\.0\.1:\d+", log.read_text())
        if m:
            return m.group(0)
        time.sleep(0.2)
    sys.exit(f"no URL in {log}:\n{log.read_text()}")


# Git identity for the person in the video.
sh('git config --global user.name "Sam Rivera" && git config --global user.email sam@finch.example'
   ' && git config --global init.defaultBranch main && git config --global advice.detachedHead false')

# Finch with three independent bugs, each in a different place:
#   iced tickets show the hot cup        public/app.js (render)
#   order notes vanish from tickets      public/app.js (a typo: ticket.notes)
#   long customer names are refused      orders.js (name limit cut to 8)
sh(f"git init -q '{FINCH}' && git -C '{ROOT}' archive HEAD:examples/finch | tar -x -C '{FINCH}'")
BUGS = [("public/app.js", "card.className = ticket.style.toLowerCase();", 'card.className = "hot";'),
        ("public/app.js", 'card.querySelector("p").textContent = ticket.note;',
         'card.querySelector("p").textContent = ticket.notes;'),
        ("orders.js", "name: z.string().trim().min(1).max(32),", "name: z.string().trim().min(1).max(8),")]
for rel, good, bad in BUGS:
    f = FINCH / rel
    assert good in f.read_text(), (rel, good)
    f.write_text(f.read_text().replace(good, bad))
sh("printf '.env\\ndist/\\n' >> .gitignore && git add . && git commit -qm 'Order rail with ticket cups'", cwd=FINCH)


def fix(path, n):
    rel, good, bad = BUGS[n]
    f = Path(path) / rel
    f.write_text(f.read_text().replace(bad, good))


# Sam's unfinished feature: a rush badge, uncommitted in her checkout.
css = FINCH / "public/style.css"
old = "article b { color: var(--accent); font-weight: bold; }"
assert old in css.read_text()
css.write_text(css.read_text().replace(old, old + "\narticle.rush { outline: 3px solid var(--accent); }"))
step("sam.diff", "git diff")
step("sam.status", "git status --short")

# The bug in main, as the shift lead sees it.
sh("npm ci --ignore-scripts --silent", cwd=FINCH)
log = OUT / ".main.log"
main = subprocess.Popen(["bash", "-c", "PORT=0 FINCH_DB=:memory: exec node server.js"], cwd=FINCH, env=ENV,
                        stdout=open(log, "w"), stderr=subprocess.STDOUT)
main_url = finch_url(log)
subprocess.run(["node", str(REC / "browser.mjs"), main_url, str(OUT / "finch-main.png")], check=True)
main.terminate()
main.wait()
log.unlink()
shutil.rmtree(FINCH / "node_modules")

# ── The manual route, for one of the three bugs ────────────────────────────
step("manual.stash", "git stash")
step("manual.branch", "git switch -c fix/iced-cup")
step("manual.install", "npm ci")
fix(FINCH, 0)
step("manual.test", "npm test 2>&1 | tail -8")
step("manual.commit", 'git commit -qam "Show the iced cup on iced tickets"')
step("manual.back", "git switch main")
step("manual.pop", "git stash pop")
sh("git branch -qD fix/iced-cup && rm -rf node_modules && git status --short | grep -q style.css", cwd=FINCH)

# ── What an agent gets from a bare `git worktree add` ──────────────────────
step("bare.add", "git worktree add -q ../finch-iced -b agent/iced-cup")
step("bare.test", "cd ../finch-iced && npm test 2>&1 | grep -m2 -E 'ERR_MODULE_NOT_FOUND|Cannot find'", expect=None)
step("bare.add2", "git worktree add -q ../finch-notes -b agent/order-notes")
step("bare.install", "cd ../finch-iced && npm ci\ncd ../finch-notes && npm ci")
log1, log2 = OUT / ".bare1.log", OUT / ".bare2.log"
s1 = subprocess.Popen(["bash", "-c", "exec npm start"], cwd=HOME / "Code/finch-iced", env=ENV,
                      stdout=open(log1, "w"), stderr=subprocess.STDOUT, start_new_session=True)
finch_url(log1)
res = subprocess.run(["bash", "-c", "npm start 2>&1"], cwd=HOME / "Code/finch-notes", env=ENV,
                     capture_output=True, text=True, timeout=60)
clash = [line for line in res.stdout.splitlines() if "EADDRINUSE" in line][:1]
assert clash, res.stdout
steps["bare.start"] = {"cwd": "~/Code/finch-iced", "cmd": "npm start", "out": log1.read_text().rstrip("\n"), "code": None}
steps["bare.clash"] = {"cwd": "~/Code/finch-notes", "cmd": "npm start", "out": "\n".join(clash), "code": res.returncode}
os.killpg(s1.pid, signal.SIGTERM)  # npm and the node server it started
s1.wait()
log1.unlink()
log2.unlink(missing_ok=True)
step("bare.list", "git worktree list")
sh("git worktree remove --force ../finch-iced && git worktree remove --force ../finch-notes"
   " && git branch -qD agent/iced-cup agent/order-notes", cwd=FINCH)

# ── Sam's agent installs Twiggle and turns it on ───────────────────────────
step("install.clone", f"git clone -q {REPO_URL} ~/.local/share/twiggle", cwd=HOME)
step("install.link", "mkdir -p ~/.local/bin && ln -s ~/.local/share/twiggle/skills/twiggle/scripts/twiggle.py"
     " ~/.local/bin/twiggle", cwd=HOME)
step("enable", "twiggle enable")
step("status.empty", "twiggle status | head -4")

# ── Three bugs, three agents, three workspaces ─────────────────────────────
out = step("a.acquire", 'twiggle acquire task/iced-cup --owner agent:iced-cup --task "fix the iced cup icon"')
LA, WA = field(out, "lease"), field(out, "path")
m = mcp([{"tool": "twiggle_acquire", "arguments": {"branch": "task/order-notes",
                                                    "task": "show order notes on tickets"}}], "mcp-b1")
WB = m["calls"][0]["result"]["path"]
out = step("c.acquire", 'twiggle acquire task/long-names --owner agent:long-names --task "allow long customer names"')
LC, WC = field(out, "lease"), field(out, "path")
EA, EC = {"LEASE": LA}, {"LEASE": LC}
step("a.deps", "twiggle deps $LEASE", env=EA)
step("c.deps", "twiggle deps $LEASE", env=EC)
mcp([{"tool": "twiggle_run", "arguments": {"receipt": "$receipt:task/order-notes",
                                           "command": ["npm", "ci", "--ignore-scripts"], "prepare": True}}], "mcp-b2")
fix(WA, 0)
fix(WB, 1)
fix(WC, 2)
test = FINCH.joinpath("test/orders.test.js").read_text()
anchor = 'assert.equal(newOrder.parse(ticket).name, "Bee");'
Path(WC, "test/orders.test.js").write_text(test.replace(
    anchor, anchor + '\n  assert.equal(newOrder.parse({ ...ticket, name: "Christopher Alexander" }).name,'
    ' "Christopher Alexander");'))
step("a.diff", "git diff -U0 | tail -2", cwd=WA)
step("c.diff", "git diff -U0 | grep '^[-+] '", cwd=WC)
step("a.test", "twiggle run $LEASE -- npm test", env=EA)
step("c.test", "twiggle run $LEASE -- npm test", env=EC)
mcp([{"tool": "twiggle_run", "arguments": {"receipt": "$receipt:task/order-notes",
                                           "command": ["git", "diff", "-U0"]}},
     {"tool": "twiggle_run", "arguments": {"receipt": "$receipt:task/order-notes", "command": ["npm", "test"]}},
     {"tool": "twiggle_run", "arguments": {"receipt": "$receipt:task/order-notes",
                                           "command": ["git", "commit", "-qam", "Show order notes on tickets"]}}],
    "mcp-b3")
step("a.commit", 'git commit -qam "Show the iced cup on iced tickets" && git log --oneline -1', cwd=WA)
step("c.commit", 'git commit -qam "Accept customer names up to 32 characters" && git log --oneline -1', cwd=WC)
step("status.three", "twiggle status | head -7")

# ── Sam never stopped ──────────────────────────────────────────────────────
step("sam.status.after", "git status --short")
css.write_text(css.read_text().replace(
    "article.rush { outline: 3px solid var(--accent); }",
    'article.rush { outline: 3px solid var(--accent); }\narticle.rush b::after { content: " · RUSH"; }'))
step("sam.commit", 'git commit -qam "Add a rush badge to urgent tickets" && git log --oneline -1')

scr = Screen(FINCH)
scr.type("twiggle ui", wait=2.5)
scr.keys("1", wait=1.2)
scr.shot("ui-worktrees")
scr.keys("q")
scr.close()

# ── Previews: every task on its own port ───────────────────────────────────
live = {}
for name, lease in (("a", LA), ("c", LC)):
    lg = OUT / f".live-{name}.log"
    live[name] = (subprocess.Popen(["bash", "-c", "twiggle run --live $LEASE -- npm start"], cwd=FINCH,
                                   env={**ENV, "LEASE": lease}, stdout=open(lg, "w"), stderr=subprocess.STDOUT), lg)
urls = {k: finch_url(lg) for k, (_, lg) in live.items()}
time.sleep(0.5)
steps["a.live"] = {"cwd": "~/Code/finch", "cmd": "twiggle run --live $LEASE -- npm start",
                   "out": live["a"][1].read_text().rstrip("\n"), "code": None}
step("status.live", "twiggle status | head -7")
subprocess.run(["node", str(REC / "browser.mjs"), urls["a"], str(OUT / "finch-task.png")], check=True)
step("a.stop", "twiggle stop $LEASE", env=EA)
step("c.stop", "twiggle stop $LEASE", env=EC)
for proc, lg in live.values():
    proc.wait(timeout=30)
    lg.unlink()

# ── Ship: release, review, merge ───────────────────────────────────────────
step("a.release", "twiggle release $LEASE", env=EA)
mcp([{"tool": "twiggle_release", "arguments": {"receipt": "$receipt:task/order-notes"}}], "mcp-b4")
# The long-names agent tried the order form with a local token and a build.
sh("printf 'FINCH_ADMIN_TOKEN=local-test-token\\n' > .env && mkdir -p dist && cp -r public/. dist/", cwd=WC)
step("c.release.refused", "twiggle release $LEASE", env=EC, expect=1)
step("c.ignored", "git status --short --ignored | grep '^!!'", cwd=WC)
step("env.set", "twiggle sensitive set .env")
step("c.release", "twiggle release $LEASE", env=EC)
step("merge", "git merge --no-edit task/iced-cup task/order-notes task/long-names")
step("main.test", "npm ci --silent && npm test 2>&1 | grep -E '^# (tests|pass|fail)'")
log = OUT / ".fixed.log"
fixed = subprocess.Popen(["bash", "-c", "PORT=0 FINCH_DB=:memory: exec node server.js"], cwd=FINCH, env=ENV,
                         stdout=open(log, "w"), stderr=subprocess.STDOUT)
subprocess.run(["node", str(REC / "browser.mjs"), finch_url(log), str(OUT / "finch-fixed.png")], check=True)
fixed.terminate()
fixed.wait()
log.unlink()
sh("rm -rf node_modules", cwd=FINCH)

# ── The next request lands in a prepared workspace ─────────────────────────
out = step("d.acquire", 'twiggle acquire task/newest-first --owner agent:newest-first --task "sort ready tickets"')
LD, WD = field(out, "lease"), field(out, "path")
ED = {"LEASE": LD}
step("d.check", "ls -d node_modules && git log --oneline -1", cwd=WD)
step("d.deps", "twiggle deps $LEASE", env=ED)
step("d.test", "twiggle run $LEASE -- npm test 2>&1 | grep -E '^# (tests|pass)'", env=ED)
step("status.reuse", "twiggle status | sed -n '1p;/^Worktrees/,/^npm/p'")

# ── And the rest ───────────────────────────────────────────────────────────
step("d.services", "twiggle run --live --services postgres $LEASE -- \\\n"
     '  sh -c \'psql "$TWIGGLE_POSTGRES_URL" -Atc "select current_database()"\'', env=ED)
mcp([{"tool": "twiggle_acquire", "arguments": {"branch": "task/receipt-printer", "task": "print receipts"}}], "mcp-e1")
owner = next(r["owner"] for r in json.loads(sh("twiggle status --json", cwd=FINCH))["worktrees"]
             if r.get("branch") == "task/receipt-printer")
scr = Screen(FINCH, cols=112, rows=16)
scr.type("twiggle recover task/receipt-printer", wait=3)
scr.type(owner, wait=3)
scr.shot("recover-done")
scr.close()
step("gc", "twiggle gc | grep -c removable")

RECEIPTS.unlink(missing_ok=True)
(OUT / "steps.json").write_text(json.dumps(steps, indent=1, ensure_ascii=False))
print(f"Recorded {len(steps)} steps to {OUT}")
