import React from "react";
import { Audio } from "@remotion/media";
import { interpolate, Sequence, staticFile, useVideoConfig } from "remotion";
import type { Timeline } from "../timeline";

export type Sfx = { at: number; name: "click" | "notify" | "pop" | "whoosh" | "success"; volume?: number };

type Props = { timeline: Timeline; cut: "main" | "vertical" | "teaser"; sfx: Sfx[]; music?: number };

/**
 * Narration on top. The music sits well below it and dips further while
 * someone is speaking, then fades out over the last 1.5 seconds.
 */
export const Soundtrack: React.FC<Props> = ({ timeline, cut, sfx, music = 0.22 }) => {
  const { fps, durationInFrames } = useVideoConfig();
  const ramp = Math.round(0.25 * fps);
  const speaking = timeline.list.map((c) => [c.from, c.from + c.frames] as const);
  const musicVolume = (f: number) => {
    // Distance into the nearest speech: 0 outside, 1 fully inside.
    let duck = 0;
    for (const [a, b] of speaking) {
      duck = Math.max(
        duck,
        interpolate(f, [a - ramp, a, b, b + ramp], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }),
      );
    }
    const level = music * (1 - 0.55 * duck);
    const intro = interpolate(f, [0, 0.6 * fps], [0, 1], { extrapolateRight: "clamp" });
    const outro = interpolate(f, [durationInFrames - 1.5 * fps, durationInFrames - 1], [1, 0], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
    return level * intro * outro;
  };
  return (
    <>
      <Audio src={staticFile("audio/music.wav")} volume={musicVolume} />
      {timeline.list.map((cue) => (
        <Sequence key={cue.id} from={cue.from} name={`VO ${cue.id}`} layout="none">
          <Audio src={staticFile(`audio/${cut}/${cue.id}.wav`)} volume={1} />
        </Sequence>
      ))}
      {sfx.map((s, i) => (
        <Sequence key={i} from={s.at} name={`SFX ${s.name}`} layout="none">
          <Audio src={staticFile(`audio/sfx-${s.name}.wav`)} volume={s.volume ?? 0.25} />
        </Sequence>
      ))}
    </>
  );
};
