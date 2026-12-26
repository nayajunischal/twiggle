# Launch video

A 59-second film in two shapes:

- `twiggle-launch.mp4` (1920×1080) for YouTube, X and the website
- `twiggle-launch-mobile.mp4` (1080×1920) for Shorts, Reels and TikTok

The headlines carry the story without sound. `twiggle-launch.srt` has captions
for both, and `script.txt` has the narration. Neither shows a version number,
so they don't need a new render for each release.

Each folder is drawn as a hotel room and its installed packages as furniture.
The `.env` message is the one `twiggle release` prints. Twiggle refuses the
release until you approve that path, then moves the file to a private backup.
The 15 tasks and the drop from 12 installs to 1 come from the
[guarded comparison](../../docs/pilot.md#guarded-comparison-and-source-only-control),
a scripted test on one Mac.

## Change it

- `index.html` is the wide version and `mobile.html` the tall one. They share
  everything in `assets/`.
- `assets/draw.js` draws the rooms and agents.
- `assets/film.js` has the headlines and movement.
- `assets/cues.js` holds the start and end of each spoken sentence. The
  movement follows it, so a new recording needs new times there.
- `assets/sfx.mp3` is mixed separately and won't follow new times.

To render with [HyperFrames](https://github.com/heygen-com/hyperframes)
(Node.js 22.19+ and FFmpeg), run this from this folder:

```sh
HYPERFRAMES_NO_TELEMETRY=1 npx hyperframes@0.10.74 render --quality delivery -o twiggle-launch.mp4
HYPERFRAMES_NO_TELEMETRY=1 npx hyperframes@0.10.74 render -c mobile.html --quality delivery -o twiggle-launch-mobile.mp4
```

## Link preview

`preview.html` draws `docs/preview.png`, the picture shown when someone shares
the website. It uses the same rooms and agents. After a change, open it in a
browser and save a 1280×640 screenshot.

## Credits

The voice is synthetic: Heart (`af_heart`) from
[Kokoro](https://github.com/hexgrad/kokoro). Fonts: Gabarito and JetBrains Mono
(SIL Open Font License). Animation: GSAP. Sound effects: Pixabay, mixed into
one track.
