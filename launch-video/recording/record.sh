#!/usr/bin/env bash
# Record every Twiggle screen used in the launch video from a real run.
#
# Builds a disposable copy of examples/finch under a demo home folder, plants
# one visible bug (iced tickets show the hot cup), then drives the real
# twiggle CLI the way three coding agents would. Every command's output is
# saved to launch-video/public/recordings/ so the video replays it verbatim.
#
#   DEMO_HOME=/home/sam launch-video/recording/record.sh
#
# DEMO_HOME is deleted and recreated. Nothing outside it changes: no agent
# setup runs, and Twiggle is enabled only in the disposable clone.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT="$ROOT/launch-video/public/recordings"
DEMO_HOME=${DEMO_HOME:-/home/sam}
TWIGGLE="$ROOT/twiggle"
PY=${PYTE_PYTHON:-python3}

case "$DEMO_HOME" in /|"$HOME"|"$ROOT"*) echo "Refusing DEMO_HOME=$DEMO_HOME" >&2; exit 1;; esac
rm -rf "$DEMO_HOME" "$OUT"
mkdir -p "$DEMO_HOME/Code" "$OUT"
export HOME="$DEMO_HOME" TERM=xterm-256color
unset GIT_DIR GIT_WORK_TREE CLAUDE_CODE_SESSION_ID CODEX_THREAD_ID OPENCODE_SESSION_ID
git config --global user.name "Sam Rivera"
git config --global user.email sam@finch.example
git config --global init.defaultBranch main

# Fictional chat IDs: one per agent host.
CLAUDE_ID=6f1c2a4e-9b7d-4c3a-8e21-5d0f7a9b3c11
CODEX_ID=0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b
OPENCODE_ID=ses_4Fh2kQ9xLm3TzR8vWp

repo="$HOME/Code/finch"
git init -q "$repo"
git -C "$ROOT" archive HEAD:examples/finch | tar -x -C "$repo"
cd "$repo"
# The planted bug: every ticket gets the hot cup.
sed -i.bak 's/card.className = ticket.style.toLowerCase();/card.className = "hot";/' public/app.js
rm public/app.js.bak
grep -q 'card.className = "hot";' public/app.js
git add . && git commit -qm "Order rail with ticket cups"

# Sam's unfinished feature: a rush badge, uncommitted in the primary checkout.
python3 - <<'EOF'
p = "public/style.css"
s = open(p).read()
old = "article b { color: var(--accent); font-weight: bold; }"
s = s.replace(old, old + "\narticle.rush { outline: 3px solid var(--accent); }"
              "\narticle.rush b::after { content: \" · RUSH\"; }")
open(p, "w").write(s)
EOF
git diff > "$OUT/main-unfinished.diff"
git status --short > "$OUT/main-status.txt"

"$TWIGGLE" enable > /dev/null

# The dashboard, captured from a real terminal session at each step.
ui_shot() { # name, then extra keys to send on the Worktrees page
  local name=$1; shift
  tmux kill-session -t twiggle-ui 2>/dev/null || true
  tmux new-session -d -s twiggle-ui -x 84 -y 22 \
    "HOME=$HOME TERM=$TERM '$TWIGGLE' -C '$repo' ui"
  sleep 2.5
  [ "$name" = ui-welcome ] || { tmux send-keys -t twiggle-ui 1; sleep 1.2; }
  for key in "$@"; do tmux send-keys -t twiggle-ui "$key"; sleep 0.8; done
  tmux capture-pane -t twiggle-ui -p -e > "$OUT/$name.ansi"
  tmux send-keys -t twiggle-ui q
  sleep 0.5
  tmux kill-session -t twiggle-ui 2>/dev/null || true
}
ui_shot ui-welcome
ui_shot ui-0

# Agent 1 (Claude Code chat): reserve, set up, fix, test, commit.
export CLAUDE_CODE_SESSION_ID=$CLAUDE_ID
"$TWIGGLE" work claude task/iced-cup --compact > "$OUT/work-claude.json"
lease=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["lease"])' "$OUT/work-claude.json")
wt=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["path"])' "$OUT/work-claude.json")
ui_shot ui-1
"$TWIGGLE" deps "$lease" > "$OUT/deps-claude.json" 2> "$OUT/deps-claude.log"
sed -i.bak 's/card.className = "hot";/card.className = ticket.style.toLowerCase();/' "$wt/public/app.js"
rm "$wt/public/app.js.bak"
git -C "$wt" diff > "$OUT/fix.diff"
git -C "$wt" diff -U0 > "$OUT/fix-u0.diff"
"$TWIGGLE" run "$lease" -- npm test > "$OUT/test-claude.txt" 2>&1
git -C "$wt" commit -qam "Show the iced cup on iced tickets"
git -C "$wt" log --oneline -1 > "$OUT/fix-commit.txt"
unset CLAUDE_CODE_SESSION_ID

# Agents 2 and 3 (Codex and OpenCode chats), sent at the same time.
CODEX_THREAD_ID=$CODEX_ID "$TWIGGLE" work codex task/order-history --compact > "$OUT/work-codex.json"
ui_shot ui-2
OPENCODE_SESSION_ID=$OPENCODE_ID "$TWIGGLE" work opencode task/setup-docs --compact > "$OUT/work-opencode.json"
ui_shot ui-worktrees
ui_shot ui-main Down Down Down

COLUMNS=120 "$TWIGGLE" status > "$OUT/status.txt"
git status --short > "$OUT/main-status-after.txt"
cmp -s "$OUT/main-status.txt" "$OUT/main-status-after.txt"
git diff > "$OUT/main-unfinished-after.diff"
cmp -s "$OUT/main-unfinished.diff" "$OUT/main-unfinished-after.diff"

# Browser previews: the bug in main, the fix in the task folder.
previews=()
start_preview() { # folder, log file
  (cd "$1" && PORT=0 FINCH_DB=:memory: exec node server.js) > "$2" 2>&1 < /dev/null &
  previews+=($!)
}
preview_url() { # log file
  for _ in $(seq 50); do grep -q 'http://' "$1" 2>/dev/null && break; sleep 0.2; done
  grep -o 'http://[^ ]*' "$1" | head -1
}
npm ci --ignore-scripts --silent > /dev/null 2>&1 # main needs its own modules for the preview
start_preview "$repo" "$OUT/.main-preview.log"
start_preview "$wt" "$OUT/.task-preview.log"
main_url=$(preview_url "$OUT/.main-preview.log")
task_url=$(preview_url "$OUT/.task-preview.log")
node "$ROOT/launch-video/recording/browser.mjs" "$main_url" "$OUT/finch-main.png" \
  "$task_url" "$OUT/finch-task.png"
kill "${previews[@]}" 2>/dev/null || true
wait 2>/dev/null || true
rm -f "$OUT"/.*-preview.log
rm -rf node_modules

# The first task is done: release its clean folder.
CLAUDE_CODE_SESSION_ID=$CLAUDE_ID "$TWIGGLE" release "$lease" > "$OUT/release-claude.json"
ui_shot ui-released

# A later task reuses that prepared folder.
export CLAUDE_CODE_SESSION_ID=7a2d3b5f-0c8e-4d4b-9f32-6e1a8b0c4d22
"$TWIGGLE" work claude task/rush-badge --compact > "$OUT/work-next.json"
next=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["lease"])' "$OUT/work-next.json")
"$TWIGGLE" deps "$next" > "$OUT/deps-next.json" 2> "$OUT/deps-next.log"
ui_shot ui-reused
unset CLAUDE_CODE_SESSION_ID

# Turn the terminal captures into JSON the video can draw as text.
for f in "$OUT"/*.ansi; do
  "$PY" -I "$ROOT/launch-video/recording/ansi_to_json.py" "$f" 84 22 > "${f%.ansi}.json"
  rm "$f"
done

echo "Recorded to $OUT"
ls "$OUT"
