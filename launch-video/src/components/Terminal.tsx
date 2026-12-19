import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import { progress, typed } from "../anim";
import { color, font } from "../theme";

export type TermLine = {
  text: string;
  at: number; // absolute frame the line appears (a command starts typing)
  cmd?: boolean;
  tone?: "muted" | "add" | "del" | "ok" | "plain";
  /** A substring to mark, and the frame the mark sweeps in. */
  mark?: { text: string; at: number };
};

type Props = { lines: TermLine[]; fontSize?: number; maxLines?: number; padding?: number; cps?: number };

/** A dark terminal that types commands and prints their recorded output. */
export const Terminal: React.FC<Props> = ({ lines, fontSize = 22, maxLines = 18, padding = 30, cps = 42 }) => {
  const frame = useCurrentFrame();
  const visible = lines.filter((l) => frame >= l.at);
  const shown = visible.slice(-maxLines);
  const last = shown[shown.length - 1];
  const blink = Math.floor(frame / 15) % 2 === 0;
  return (
    <div style={{ padding, fontFamily: font.mono, fontSize, lineHeight: 1.6, color: color.terminalText }}>
      {shown.map((line, i) => {
        const text = line.cmd ? typed(line.text, frame, line.at, cps) : line.text;
        const typing = line.cmd && text.length < line.text.length;
        const tone = {
          muted: color.terminalMuted,
          add: "#B9F27A",
          del: "#F29A8A",
          ok: color.leaf,
          plain: color.terminalText,
        }[line.tone ?? "plain"];
        const bg = line.tone === "add" ? "rgba(173,250,48,0.12)" : line.tone === "del" ? "rgba(242,154,138,0.12)" : undefined;
        const fadeIn = line.cmd ? 1 : interpolate(frame, [line.at, line.at + 5], [0, 1], { extrapolateRight: "clamp" });
        return (
          <div key={`${line.at}-${i}`} style={{ whiteSpace: "pre", opacity: fadeIn, background: bg, color: tone, minHeight: fontSize * 1.6 }}>
            {line.cmd ? <span style={{ color: color.leaf, fontWeight: 700 }}>{"$ "}</span> : null}
            {line.mark ? <Marked text={text} mark={line.mark} frame={frame} /> : text}
            {(typing || (line === last && line.cmd)) && blink ? (
              <span style={{ display: "inline-block", width: fontSize * 0.55, height: fontSize * 1.1, background: color.terminalText, verticalAlign: "middle", marginLeft: 2 }} />
            ) : null}
          </div>
        );
      })}
    </div>
  );
};

const Marked: React.FC<{ text: string; mark: { text: string; at: number }; frame: number }> = ({ text, mark, frame }) => {
  const i = text.indexOf(mark.text);
  if (i < 0) return <>{text}</>;
  const p = progress(frame, mark.at, 10);
  return (
    <>
      {text.slice(0, i)}
      <span
        style={{
          position: "relative",
          color: p > 0.5 ? color.ink : undefined,
          fontWeight: 700,
          backgroundImage: `linear-gradient(${color.leaf}, ${color.leaf})`,
          backgroundRepeat: "no-repeat",
          backgroundSize: `${p * 100}% 100%`,
          borderRadius: 4,
        }}
      >
        {mark.text}
      </span>
      {text.slice(i + mark.text.length)}
    </>
  );
};
