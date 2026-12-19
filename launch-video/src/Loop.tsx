import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { progress } from "./anim";
import { Paper } from "./components/Bits";
import { Tui } from "./components/Tui";
import { Window } from "./components/Window";
import { story, tilde, ui } from "./data";
import { color, font } from "./theme";

// A silent, seamless homepage loop: three chats send tasks, each lands on its
// own branch in the real dashboard, the first is released, then it repeats.
export const LOOP_FRAMES = 14 * 30;

const STEPS = [
  { at: 0, screen: ui.empty },
  { at: 50, screen: ui.one },
  { at: 110, screen: ui.two },
  { at: 170, screen: ui.three },
  { at: 290, screen: ui.released },
];
const CHATS = story.tasks.map((t, i) => ({ ...t, at: 26 + i * 60 }));
const FADE_OUT = LOOP_FRAMES - 30; // everything clears, then the loop restarts empty

export const Loop: React.FC = () => {
  const frame = useCurrentFrame();
  const current = [...STEPS].reverse().find((s) => frame >= s.at) ?? STEPS[0];
  const flash = STEPS.find((s) => s.at > 0 && frame >= s.at && frame < s.at + 14);
  const reset = interpolate(frame, [FADE_OUT, LOOP_FRAMES - 8], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const back = interpolate(frame, [FADE_OUT, LOOP_FRAMES - 8], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <AbsoluteFill>
      <Paper />
      <div style={{ position: "absolute", left: 90, top: 150, width: 600, display: "flex", flexDirection: "column", gap: 26 }}>
        {CHATS.map((t) => {
          const p = progress(frame, t.at, 16) * reset;
          return (
            <div
              key={t.client}
              style={{
                opacity: p,
                translate: `${(1 - p) * -30}px 0`,
                background: color.card,
                borderRadius: 20,
                border: `1px solid ${color.line}`,
                boxShadow: "0 16px 40px rgba(32,36,38,0.10)",
                padding: "22px 26px",
                fontFamily: font.sans,
              }}
            >
              <div style={{ fontSize: 18, fontWeight: 700, color: color.inkSoft, letterSpacing: 0.4 }}>{t.client}</div>
              <div style={{ fontSize: 28, color: color.ink, marginTop: 6 }}>{t.prompt}</div>
              <div style={{ marginTop: 12, fontFamily: font.mono, fontSize: 19, color: color.leafDeep, opacity: progress(frame, t.at + 22, 10) }}>
                <div>✓ {t.receipt.branch}</div>
                <div style={{ color: color.inkSoft, marginLeft: 24 }}>{tilde(t.receipt.path).replace(/^(~\/Code\/\.twiggle-)[0-9a-f]+\//, "$1…/")}</div>
              </div>
            </div>
          );
        })}
      </div>
      <Window title="twiggle ui — finch" dark width={1100} height={600} style={{ left: 740, top: 240 }}>
        <div style={{ padding: "16px 14px", position: "relative" }}>
          <div style={{ opacity: reset }}>
            <Tui screen={current.screen} fontSize={20} rows={[0, 16]} />
          </div>
          <div style={{ position: "absolute", inset: "16px 14px", opacity: back }}>
            <Tui screen={ui.empty} fontSize={20} rows={[0, 16]} />
          </div>
          {flash ? (
            <div style={{ position: "absolute", left: 0, right: 0, top: 16 + 7 * 30, height: 30, background: color.leaf, opacity: 0.25 * (1 - progress(frame, flash.at, 14)) }} />
          ) : null}
        </div>
      </Window>
    </AbsoluteFill>
  );
};
