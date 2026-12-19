import React from "react";
import type { TuiScreen } from "../data";
import { color, font } from "../theme";

type Props = {
  screen: TuiScreen;
  fontSize?: number;
  /** Only draw these rows (inclusive start, exclusive end). */
  rows?: [number, number];
  /** Rows to ring, e.g. the protected main row. */
  ring?: { row: number; opacity: number; tone?: string }[];
  dim?: { row: number; opacity: number }[];
};

/** Draws a recorded `twiggle ui` screen cell for cell, as the terminal showed it. */
export const Tui: React.FC<Props> = ({ screen, fontSize = 22, rows, ring = [], dim = [] }) => {
  const [start, end] = rows ?? [0, screen.rows.length];
  const lineHeight = fontSize * 1.5;
  const charWidth = fontSize * 0.6; // JetBrains Mono advance width
  return (
    <div style={{ position: "relative", fontFamily: font.mono, fontSize, lineHeight: `${lineHeight}px`, color: color.terminalText }}>
      {screen.rows.slice(start, end).map((spans, y) => {
        const fade = dim.find((d) => d.row === start + y);
        return (
          <div key={y} style={{ whiteSpace: "pre", height: lineHeight, opacity: fade ? fade.opacity : 1 }}>
            {spans.map((s, x) => (
              <span
                key={x}
                style={{
                  fontWeight: s.bold ? 700 : 400,
                  background: s.reverse ? color.terminalText : undefined,
                  color: s.reverse ? color.terminal : undefined,
                }}
              >
                {s.text}
              </span>
            ))}
          </div>
        );
      })}
      {ring.map((r) => {
        const spans = screen.rows[r.row];
        const text = spans.map((s) => s.text).join("");
        const left = text.search(/\S/) - 1;
        const right = text.trimEnd().length + 1;
        return (
          <div
            key={r.row}
            style={{
              position: "absolute",
              top: (r.row - start) * lineHeight - 4,
              left: Math.max(0, left) * charWidth,
              width: (right - Math.max(0, left)) * charWidth,
              height: lineHeight + 8,
              borderRadius: 10,
              border: `3px solid ${r.tone ?? color.leaf}`,
              boxShadow: `0 0 0 6px ${r.tone ?? color.leaf}33`,
              opacity: r.opacity,
            }}
          />
        );
      })}
    </div>
  );
};

/** Row index of the first line containing `text`. */
export const rowOf = (screen: TuiScreen, text: string) =>
  screen.rows.findIndex((spans) => spans.map((s) => s.text).join("").includes(text));
