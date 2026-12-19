import React from "react";
import { useCurrentFrame } from "remotion";
import { typed } from "../anim";
import { color, font } from "../theme";

type Props = {
  /** Diff body lines: " " context or "+" lines Sam is typing. */
  lines: string[];
  startLine: number;
  /** Frame the first added line starts typing; null shows them typed. */
  typeFrom: number | null;
  /** Stop typing here (the hook freezes the cursor when the bug lands). */
  pauseAt?: number;
  resumeAt?: number;
  fontSize?: number;
  cps?: number;
};

/** A light code editor showing Sam's unfinished change, typed live. */
export const Editor: React.FC<Props> = ({ lines, startLine, typeFrom, pauseAt, resumeAt, fontSize = 22, cps = 30 }) => {
  const frame = useCurrentFrame();
  // Typing clock: runs from typeFrom, holds between pauseAt and resumeAt.
  let clock = frame;
  if (pauseAt !== undefined && frame > pauseAt) {
    clock = resumeAt !== undefined && frame > resumeAt ? frame - (resumeAt - pauseAt) : pauseAt;
  }
  // Typing budget in characters, spent across the added lines in order.
  let budget = typeFrom === null ? Infinity : typed("x".repeat(10000), clock, typeFrom, cps).length;
  const shownChars = lines.map((line) => {
    if (!line.startsWith("+")) return line.length - 1;
    const shown = Math.min(line.length - 1, Math.max(0, budget));
    budget -= line.length - 1;
    return shown;
  });
  const addedIdx = lines.map((l, i) => (l.startsWith("+") ? i : -1)).filter((i) => i >= 0);
  // The cursor sits on the last added line that has started, else the first.
  const started = addedIdx.filter((i) => shownChars[i] > 0);
  const cursorLine = started.length ? started[started.length - 1] : addedIdx[0];
  const typing = typeFrom !== null && frame >= typeFrom && (pauseAt === undefined || frame <= pauseAt || (resumeAt !== undefined && frame > resumeAt));
  const blink = typing || Math.floor(frame / 15) % 2 === 0;
  return (
    <div style={{ padding: "26px 0", fontFamily: font.mono, fontSize, lineHeight: 1.75 }}>
      {lines.map((line, i) => {
        const isAdded = line.startsWith("+");
        const drawn = (j: number) => !lines[j].startsWith("+") || shownChars[j] > 0 || j === cursorLine;
        if (!drawn(i)) return null;
        const number = startLine + lines.slice(0, i).filter((_, j) => drawn(j)).length;
        const text = line.slice(1, 1 + shownChars[i]);
        return (
          <div
            key={i}
            style={{
              display: "flex",
              whiteSpace: "pre",
              background: isAdded ? "rgba(173, 250, 48, 0.16)" : undefined,
              borderLeft: `4px solid ${isAdded ? color.leafDeep : "transparent"}`,
            }}
          >
            <span style={{ width: fontSize * 3.4, textAlign: "right", paddingRight: fontSize, color: "#B5AC9C", flexShrink: 0 }}>
              {number}
            </span>
            <span style={{ color: color.ink }}>
              {highlightCss(text)}
              {cursorLine === i && blink ? (
                <span style={{ display: "inline-block", width: 3, height: fontSize * 1.15, background: color.ink, verticalAlign: "middle", marginLeft: 1 }} />
              ) : null}
            </span>
          </div>
        );
      })}
    </div>
  );
};

/** Minimal CSS coloring: selectors ink, properties bark, values rust. */
function highlightCss(text: string): React.ReactNode {
  const brace = text.indexOf("{");
  if (brace < 0) return text;
  const selector = text.slice(0, brace);
  const body = text.slice(brace);
  const parts = body.split(/([a-z-]+:)/g);
  return (
    <>
      <span style={{ color: color.ink, fontWeight: 700 }}>{selector}</span>
      {parts.map((p, i) =>
        /^[a-z-]+:$/.test(p) ? (
          <span key={i} style={{ color: color.bark }}>{p}</span>
        ) : (
          <span key={i} style={{ color: color.rust }}>{p}</span>
        ),
      )}
    </>
  );
}
