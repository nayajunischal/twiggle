# Launch video

`twiggle-launch.mp4` is a 59-second film for X, YouTube and the website
(1920×1080, 30 fps). The headlines carry the story without sound.
`twiggle-launch.srt` has the captions to upload with it, and `script.txt` has
the narration.

Each folder is drawn as a hotel room and its installed packages as furniture.
The `.env` message is the one `twiggle release` prints. Twiggle refuses the
release until you approve that path, then moves the file to a private backup.
The 15 tasks and the drop from 12 installs to 1 come from the
[guarded comparison](../../docs/pilot.md#guarded-comparison-and-source-only-control),
a scripted test on one Mac.

## Change it

- `assets/draw.js` draws the rooms and agents.
- `assets/film.js` has the headlines and movement.
- `assets/cues.js` holds the start and end of each spoken sentence. The
  movement follows it, so a new recording needs new times there.
- `assets/sfx.mp3` is mixed separately and won't follow new times.

To render with [HyperFrames](https://github.com/heygen-com/hyperframes)
(Node.js 22.19+ and FFmpeg), run this from this folder:

```sh
HYPERFRAMES_NO_TELEMETRY=1 npx hyperframes@0.10.74 render --quality delivery -o twiggle-launch.mp4
```

## Credits

The voice is synthetic: Heart (`af_heart`) from
[Kokoro](https://github.com/hexgrad/kokoro). Fonts: Gabarito and JetBrains Mono
(SIL Open Font License). Animation: GSAP. Sound effects: Pixabay, mixed into
one track.
