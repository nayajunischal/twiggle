# Twiggle launch video

A Remotion project, separate from Twiggle itself, that renders the launch
video from a real Twiggle run. Nothing here changes how Twiggle works.

| Output | Composition | Size | Length |
| --- | --- | --- | --- |
| Launch video | `Main` | 1920×1080, 30 fps | 55 s |
| Vertical cut | `Vertical` | 1080×1920, 30 fps | 25 s |
| Social teaser | `Teaser` | 1080×1080, 30 fps | 15 s |
| Homepage loop | `Loop` | 1920×1080, 30 fps, silent | 14 s |

Docs: [strategy](docs/strategy.md) · [voiceover script](docs/script.md) ·
[storyboard](docs/storyboard.md). Captions (SRT and WebVTT) are in
[`captions/`](captions).

## Rebuild everything

Needs Node.js 22+, Python 3.9+, Git, tmux, FFmpeg and Playwright's Chromium.

```sh
cd launch-video
npm ci

# 1. Record: a disposable Finch repo, a planted bug, real twiggle commands.
#    DEMO_HOME is wiped and recreated. pyte draws the dashboard captures.
python3 -m venv .venv && .venv/bin/pip install pyte kokoro-onnx soundfile numpy scipy
PYTE_PYTHON=.venv/bin/python DEMO_HOME=/home/sam recording/record.sh
node scripts/import-recordings.mjs

# 2. Voiceover (Kokoro, Apache-2.0, runs locally). Model files from
#    https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0
.venv/bin/python voiceover/synth.py kokoro-v1.0.onnx voices-v1.0.bin

# 3. Music and interface sounds, synthesized from scratch.
.venv/bin/python music/compose.py

# 4. Captions, preview and render.
npm run captions
npm run studio
npm run render          # writes out/*.mp4
```

If Remotion can't download its browser, point it at a local Chrome Headless
Shell: `REMOTION_BROWSER=/path/to/chrome-headless-shell npm run render`.

## How it fits together

- **`recording/record.sh`** runs the story for real: Sam's uncommitted edit on
  `main`, three agents reserving `task/*` branches with `twiggle work`, the
  fix, `npm test`, the commit, release and reuse. It saves every output to
  `public/recordings/`, captures `twiggle ui` through tmux at each step, and
  screenshots the bug and the fix in two live Finch previews with Playwright.
- **`src/recordings.json`** bundles those outputs. `src/data.ts` reads all
  on-screen Twiggle text from it, so commit hashes, IDs and paths always match
  the last recording.
- **`voiceover/script.json` → `src/timings.json`**: one audio file per cue,
  with each sentence's start and end. `src/pacing.json` sets the silence
  before each cue. `src/timeline.ts` turns both into frames, and every scene
  is timed from them, so re-recording the voice re-times the video.
- **`src/components/Soundtrack.tsx`** dips the music under speech and fades it out.

## Things to change

- **Repo URL and tagline** on the end cards: `story` in `src/data.ts`.
- **Wording:** edit `voiceover/script.json`, rerun `synth.py`, then
  `npm run captions`.
- **Pacing:** `src/pacing.json`.
- **Voice:** `voice` in `voiceover/script.json`. Kokoro's other voices
  include `am_michael` and `bf_emma`. For a human or cloud voice, replace the
  WAVs in `public/audio/<cut>/` and update `src/timings.json` to match.

Fonts: Inter and JetBrains Mono (both SIL OFL), bundled through Fontsource.
