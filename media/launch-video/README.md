# Launch video

`twiggle-launch.mp4` is a 30-second film for X, YouTube and the website
(1920×1080, 30 fps). It reads without sound.

The code, diffs and `git stash` output come from a disposable copy of
[Finch](../../examples/finch) with name validation loosened to stage the bug.
The three tasks ran through Twiggle, and their test counts are real. The edits
were scripted rather than written live by the named agents. The timing is
animated.

## Change it

The titles and windows are in `index.html`. The timing is in `assets/film.js`.
Keystroke sounds are baked into `assets/foley.mp3`, so retiming the typing
means replacing that file. To render with
[HyperFrames](https://github.com/heygen-com/hyperframes) (Node.js 22.19+ and
FFmpeg), run this from this folder:

```sh
HYPERFRAMES_NO_TELEMETRY=1 npx hyperframes@0.10.74 render --quality delivery -o twiggle-launch.mp4
```

Fonts: Gabarito and JetBrains Mono (SIL Open Font License). Animation: GSAP.
Sound effects: Pixabay, mixed into one track.
