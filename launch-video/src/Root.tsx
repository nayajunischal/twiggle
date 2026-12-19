import React, { useEffect, useState } from "react";
import { Composition, continueRender, delayRender } from "remotion";
import { Film } from "./film/Film";
import { FPS, TOTAL } from "./film/timeline";
import { fontsLoaded } from "./theme";

/** Holds every frame until the local fonts are ready. */
const Fonts: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [handle] = useState(() => delayRender("Loading fonts"));
  useEffect(() => {
    fontsLoaded.then(() => continueRender(handle));
  }, [handle]);
  return <>{children}</>;
};

const Main: React.FC = () => (
  <Fonts>
    <Film />
  </Fonts>
);

export const Root: React.FC = () => (
  <Composition id="Film" component={Main} durationInFrames={Math.ceil(TOTAL * FPS)} fps={FPS} width={1920} height={1080} />
);
