# Twiggle walkthrough and launch cut

A Remotion project, separate from Twiggle itself, that renders two videos from
one real, recorded Twiggle run. Nothing here changes how Twiggle works.

| Output | Composition | Size | Length |
| --- | --- | --- | --- |
| Step-by-step walkthrough, 16 chapters | `Walkthrough` | 1920×1080, 30 fps | about 7 min |
| Launch cut | `Launch` | 1920×1080, 30 fps | about 60 s |

Lengths follow your voice recording; until you record, they use estimates.

Docs: [strategy](docs/strategy.md) · [recording script](docs/recording-script.md).
Captions (SRT and WebVTT) and YouTube chapter markers are in [`captions/`](captions).

## Record your voice

1. Open [docs/recording-script.md](docs/recording-script.md). Each row is one
   file to record, named by its cue ID (`c06c.wav`, `L04.wav`).
2. Put the WAVs in `public/voice/`.
3. Run `npm run data`, then `npm run render`.

Each cue is timed to your take: leading and trailing silence is trimmed, and
captions and chapter markers are rewritten to match. Cues you haven't
recorded keep an estimated length, so you can do one chapter at a time.

## Rebuild from scratch

Needs Node.js 22+, Python 3.9+, Git 2.35+, tmux, FFmpeg, Docker (for the
Postgres and Redis chapter, with `postgres:17-bookworm` and `redis:7-alpine`
pulled) and Playwright's Chromium.

```sh
cd launch-video
npm ci

# 1. Record: installs Twiggle from GitHub into a disposable home folder, builds
#    a copy of examples/finch with one visible bug, and runs every step.
#    DEMO_HOME is wiped and recreated. pyte draws the terminal screen captures.
python3 -m venv .venv && .venv/bin/pip install pyte numpy scipy soundfile
PYTE_PYTHON=.venv/bin/python DEMO_HOME=/home/sam python3 recording/walkthrough.py

# 2. Music bed for the launch cut, synthesized from scratch.
.venv/bin/python music/compose.py

# 3. Timings, captions, recording script; then preview and render.
npm run data
npm run studio
npm run render          # writes out/*.mp4 and normalizes loudness
```

If Remotion can't download its browser, point it at a local Chrome Headless
Shell: `REMOTION_BROWSER=/path/to/chrome-headless-shell npm run render`.

## How it fits together

- **`recording/walkthrough.py`** runs every step for real, with a clean
  environment so no agent session leaks in. Agents appear only through generic
  routes: `recording/mcp_client.py` speaks MCP to `twiggle mcp` exactly as
  any MCP client would, and shell agents use `twiggle acquire --owner`.
  It writes `public/walkthrough/`: each command with its output and exit code,
  terminal screen captures, the MCP session, and two browser screenshots.
- **`voiceover/walkthrough.json`** is the script: chapters, cues, the words
  for each cue, and which recordings it shows. The launch cut reuses cues by
  reference with its own shorter words.
- **`scripts/walkthrough-data.mjs`** times every cue (from `public/voice/`
  or an estimate), and writes `src/walkthrough/timings.json`, the captions,
  chapter markers and `docs/recording-script.md`.
- **`src/walkthrough/`** draws it: a terminal that types the recorded
  commands, a panel for what your agent did, dashboard captures, and
  highlights on the lines that matter.

## Things to change

- **Words:** edit `say` in `voiceover/walkthrough.json`, then `npm run data`.
- **What a cue shows:** its `items`. `show` trims output (`head:N`, `tail:N`,
  `grep:REGEX`, `keys:a,b`), and every trim is marked ⋮ on screen. `hl`
  highlights lines by regex.
- **Pacing without a recording:** `WORDS_PER_SECOND` and the gaps at the top
  of `scripts/walkthrough-data.mjs`.

Fonts: Inter and JetBrains Mono (both SIL OFL), bundled through Fontsource.
