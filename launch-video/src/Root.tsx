import React, { useEffect, useState } from "react";
import { Audio } from "@remotion/media";
import { Composition, continueRender, delayRender, interpolate, staticFile, useVideoConfig } from "remotion";
import { fontsLoaded } from "./theme";
import { Walkthrough, walkthroughFrames } from "./walkthrough/Walkthrough";

/** Holds every frame until the local fonts are ready. */
const Fonts: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [handle] = useState(() => delayRender("Loading fonts"));
  useEffect(() => {
    fontsLoaded.then(() => continueRender(handle));
  }, [handle]);
  return <>{children}</>;
};

const Full: React.FC = () => (
  <Fonts>
    <Walkthrough cut="walkthrough" />
  </Fonts>
);

/** The short cut, with the original music bed kept low under the voice. */
const Launch: React.FC = () => {
  const { fps, durationInFrames } = useVideoConfig();
  const volume = (f: number) =>
    0.1 *
    interpolate(f, [0, fps], [0, 1], { extrapolateRight: "clamp" }) *
    interpolate(f, [durationInFrames - 2 * fps, durationInFrames - 1], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <Fonts>
      <Walkthrough cut="launch" />
      <Audio src={staticFile("audio/music.wav")} volume={volume} loop />
    </Fonts>
  );
};

export const Root: React.FC = () => (
  <>
    <Composition id="Walkthrough" component={Full} durationInFrames={walkthroughFrames("walkthrough")} fps={30} width={1920} height={1080} />
    <Composition id="Launch" component={Launch} durationInFrames={walkthroughFrames("launch")} fps={30} width={1920} height={1080} />
  </>
);
