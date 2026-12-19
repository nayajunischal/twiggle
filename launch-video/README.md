# Twiggle: The Next Task

A Remotion project, separate from Twiggle itself, that renders a 110-second
product film. Nothing here changes how Twiggle works.

| Output | Composition | Size | Length |
| --- | --- | --- | --- |
| `out/twiggle-the-next-task.mp4` | `Film` | 1920×1080, 48 fps | about 110 s |

Captions (SRT and WebVTT) are in [`captions/`](captions). The strategy is in
[docs/strategy.md](docs/strategy.md).

## The story

Sam is one CSS change away from finishing the new kiosk when three requests
land in the team chat: a checkout hotfix, store hours for the mobile beta, and
a fall-menu preview for Legal. Three installs start crawling. Her friend Jay
sees she's stuck and suggests Twiggle. Sam asks her agent to set it up, sends
one message for three tasks, and keeps working while each task gets its own
workspace and its tests pass. One workspace can't be released yet: Git
ignores its `.env`, which holds a staging key. Sam approves a private backup,
and the workspace is released clean. When mobile asks for one more change,
Twiggle picks the workspace whose lockfile and setup already match, so the
agent goes straight to tests with no install.

## Build it

Needs Node.js 22+, Python 3.9+ and FFmpeg.

```sh
cd launch-video
npm ci
python3 -m venv .venv && .venv/bin/pip install kokoro-onnx numpy scipy soundfile

# 1. Narration: Kokoro (Apache-2.0), voice af_heart, runs locally. Model files:
#    https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0
.venv/bin/python voiceover/synth.py kokoro-v1.0.onnx voices-v1.0.bin

# 2. Scene timing and captions, from the narration.
npm run data

# 3. Music bed, synthesized from scratch to the film's length.
.venv/bin/python music/compose.py

# 4. Preview, then render (also normalizes loudness to -16 LUFS).
npm run studio
npm run render
```

If Remotion can't download its browser, point it at a local Chrome Headless
Shell: `REMOTION_BROWSER=/path/to/chrome-headless-shell npm run render`.

## How it fits together

- **`voiceover/film.json`**: the script. One beat per scene, the sentences
  spoken in it, and a minimum length for beats that need more picture than
  words.
- **`voiceover/synth.py`**: speaks each beat and writes
  `public/film/voice/<beat>.wav` and `src/film/voice.json`, with the start
  and end of every sentence.
- **`scripts/film-data.mjs`**: lays the beats end to end (each lasts its
  narration plus a lead-in and a breath, or its minimum) and writes
  `src/film/timing.json` and the captions.
- **`src/film/`**: the film. `scenes.tsx` holds the 15 scenes, timed to their
  sentences; `chat.tsx` is the team chat; `pieces.tsx` the editor, kiosk,
  dashboard and agent windows; `ui.tsx` the wallpaper, windows, cursor and
  avatars; `Film.tsx` cross-fades the scenes and mixes voice and music, with
  the music ducked under speech.

## Things to change

- **Words:** edit `voiceover/film.json`, then rerun `synth.py` and
  `npm run data`. Scenes follow the new timing.
- **Voice:** `voice` in `voiceover/film.json` (Kokoro voices include
  `af_heart`, `am_michael`, `bf_emma`).
- **What a scene shows:** its component in `src/film/scenes.tsx`. Every
  on-screen moment is keyed to a sentence start (`b.s[i]`).

Fonts: Inter and JetBrains Mono (both SIL OFL), bundled through Fontsource.
The team chat, avatars, wallpaper and kiosk are drawn from scratch; no
third-party logos or artwork.
