import React from "react";
import { Audio } from "@remotion/media";
import { AbsoluteFill, interpolate, Sequence, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { SCENES } from "./scenes";
import { beats } from "./timeline";
import { ease, Wallpaper } from "./ui";

const XF = 0.55; // cross-fade between scenes, in seconds

export const Film: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const T = frame / fps;

  // Music sits low and dips further while the voice speaks.
  const speech = beats.map((b) => [b.start + b.s[0], b.start + b.e[b.e.length - 1]] as const);
  const music = (f: number) => {
    const s = f / fps;
    let duck = 0;
    for (const [a, z] of speech) duck = Math.max(duck, interpolate(s, [a - 0.3, a, z, z + 0.5], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }));
    const edges = interpolate(f, [0, fps * 1.2, durationInFrames - fps * 2.5, durationInFrames - 1], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
    return 0.16 * (1 - 0.5 * duck) * edges;
  };

  return (
    <AbsoluteFill style={{ background: "#2E5C52" }}>
      <Wallpaper t={T} />
      {beats.map((b, i) => {
        const end = b.start + b.dur;
        const last = i === beats.length - 1;
        if (T < b.start - XF / 2 || (!last && T > end + XF / 2)) return null;
        const pin = i === 0 ? 1 : ease(T, b.start - XF / 2, XF);
        const pout = last ? 0 : ease(T, end - XF / 2, XF);
        const Scene = SCENES[b.id];
        return (
          <AbsoluteFill key={b.id} style={{ opacity: pin * (1 - pout), transform: `scale(${1 + 0.015 * (1 - pin) - 0.015 * pout})`, filter: pin < 1 || pout > 0 ? `blur(${3 * (1 - pin) + 3 * pout}px)` : undefined }}>
            <Scene t={T - b.start} b={b} />
          </AbsoluteFill>
        );
      })}
      <Audio src={staticFile("film/music.ogg")} volume={music} />
      {beats.map((b) => (
        <Sequence key={b.id} from={Math.round((b.start + b.s[0]) * fps)} durationInFrames={Math.ceil((b.speech + 0.3) * fps)} layout="none" name={`Voice ${b.id}`}>
          <Audio src={staticFile(`film/voice/${b.id}.wav`)} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};
