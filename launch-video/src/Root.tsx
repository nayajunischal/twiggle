import React, { useEffect, useState } from "react";
import { Composition, continueRender, delayRender } from "remotion";
import { Loop, LOOP_FRAMES } from "./Loop";
import { Main } from "./Main";
import { Teaser } from "./Teaser";
import { fontsLoaded } from "./theme";
import { FPS, main, teaser, vertical } from "./timeline";
import { Vertical } from "./Vertical";

/** Holds every frame until the local fonts are ready. */
const Fonts: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [handle] = useState(() => delayRender("Loading fonts"));
  useEffect(() => {
    fontsLoaded.then(() => continueRender(handle));
  }, [handle]);
  return <>{children}</>;
};

const withFonts = (C: React.FC) => {
  const Wrapped: React.FC = () => (
    <Fonts>
      <C />
    </Fonts>
  );
  return Wrapped;
};

export const Root: React.FC = () => (
  <>
    <Composition id="Main" component={withFonts(Main)} durationInFrames={main.total} fps={FPS} width={1920} height={1080} />
    <Composition id="Vertical" component={withFonts(Vertical)} durationInFrames={vertical.total} fps={FPS} width={1080} height={1920} />
    <Composition id="Teaser" component={withFonts(Teaser)} durationInFrames={teaser.total} fps={FPS} width={1080} height={1080} />
    <Composition id="Loop" component={withFonts(Loop)} durationInFrames={LOOP_FRAMES} fps={FPS} width={1920} height={1080} />
  </>
);
