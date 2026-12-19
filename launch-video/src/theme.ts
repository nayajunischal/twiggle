import { loadFont } from "@remotion/fonts";
import interUrl from "@fontsource-variable/inter/files/inter-latin-wght-normal.woff2";
import mono400 from "@fontsource/jetbrains-mono/files/jetbrains-mono-latin-400-normal.woff2";
import mono700 from "@fontsource/jetbrains-mono/files/jetbrains-mono-latin-700-normal.woff2";

// Colors taken from the Twiggle squirrel (skills/twiggle/assets/twiggle.svg)
// and the terminal picker's teal accent.
export const color = {
  paper: "#F6F1E8",
  cream: "#FFEDC9",
  card: "#FFFDF8",
  ink: "#202426",
  inkSoft: "#5B5F61",
  line: "#E4DCCD",
  terminal: "#202426",
  terminalSurface: "#303638",
  terminalText: "#E9E6DF",
  terminalMuted: "#8D9496",
  orange: "#D88B50",
  rust: "#BD7444",
  bark: "#693C29",
  leaf: "#ADFA30",
  leafDeep: "#5E9E1E",
  teal: "#0F8C7E",
  alert: "#C8553D",
};

export const font = {
  sans: "Inter, system-ui, sans-serif",
  mono: "'JetBrains Mono', ui-monospace, monospace",
};

export const fontsLoaded = Promise.all([
  loadFont({ family: "Inter", url: interUrl, weight: "100 900" }),
  loadFont({ family: "JetBrains Mono", url: mono400, weight: "400" }),
  loadFont({ family: "JetBrains Mono", url: mono700, weight: "700" }),
]);

export const shadow = "0 30px 80px rgba(32, 36, 38, 0.16), 0 6px 18px rgba(32, 36, 38, 0.08)";
