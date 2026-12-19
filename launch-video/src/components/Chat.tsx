import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import { progress, typed, typingEnd } from "../anim";
import { color, font } from "../theme";

export type ChatMessage = {
  role: "you" | "agent";
  text: string;
  at: number; // a "you" message starts typing here; an agent line appears here
  lines?: string[]; // agent bullet lines, each appearing in turn
  lineGap?: number;
};

type Props = { messages: ChatMessage[]; fontSize?: number; cps?: number; sentAt?: number[] };

/**
 * A generic agent chat. Works the same way in Claude Code, Codex or OpenCode:
 * you describe the task in your own words; the agent reports back.
 */
export const Chat: React.FC<Props> = ({ messages, fontSize = 24, cps = 40 }) => {
  const frame = useCurrentFrame();
  return (
    <div style={{ padding: 28, display: "flex", flexDirection: "column", gap: 18, fontFamily: font.sans, fontSize }}>
      {messages.map((m, i) => {
        if (frame < m.at) return null;
        if (m.role === "you") {
          const shown = typed(m.text, frame, m.at, cps);
          const done = frame >= typingEnd(m.text, m.at, cps) + 6;
          return (
            <div key={i} style={{ alignSelf: "flex-end", maxWidth: "88%" }}>
              <div
                style={{
                  background: done ? color.ink : "#EFE8DC",
                  color: done ? color.paper : color.ink,
                  borderRadius: 18,
                  borderBottomRightRadius: 6,
                  padding: "14px 20px",
                  lineHeight: 1.4,
                  border: done ? "none" : `1px dashed ${color.line}`,
                }}
              >
                {shown}
                {!done ? <span style={{ opacity: Math.floor(frame / 12) % 2 ? 0 : 1 }}>|</span> : null}
              </div>
            </div>
          );
        }
        const appear = progress(frame, m.at, 10);
        return (
          <div key={i} style={{ maxWidth: "94%", opacity: appear, translate: `0 ${(1 - appear) * 12}px` }}>
            <div style={{ fontSize: fontSize * 0.7, fontWeight: 700, color: color.inkSoft, marginBottom: 6, letterSpacing: 0.5 }}>AGENT</div>
            <div style={{ lineHeight: 1.45, color: color.ink }}>{m.text}</div>
            {(m.lines ?? []).map((line, j) => {
              const at = m.at + 8 + j * (m.lineGap ?? 12);
              const o = interpolate(frame, [at, at + 6], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
              return (
                <div key={j} style={{ opacity: o, display: "flex", gap: 10, marginTop: 8, fontSize: fontSize * 0.86, lineHeight: 1.4 }}>
                  <span style={{ color: color.leafDeep, fontWeight: 700 }}>✓</span>
                  <span style={{ fontFamily: line.startsWith("`") ? font.mono : undefined }}>{renderInlineCode(line)}</span>
                </div>
              );
            })}
          </div>
        );
      })}
    </div>
  );
};

/** `code` spans in mono. */
export function renderInlineCode(text: string): React.ReactNode {
  return text.split(/(`[^`]+`)/g).map((part, i) =>
    part.startsWith("`") ? (
      <code key={i} style={{ fontFamily: font.mono, fontSize: "0.92em", background: "#EFE8DC", borderRadius: 6, padding: "1px 7px" }}>
        {part.slice(1, -1)}
      </code>
    ) : (
      <span key={i}>{part}</span>
    ),
  );
}
