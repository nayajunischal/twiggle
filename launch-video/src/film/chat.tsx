import React from "react";
import { appear, Box, Face, k, NAMES, sans } from "./ui";

export type ChatMsg = { who: string; time: string; text: React.ReactNode; at: number; react?: string; link?: string; faded?: boolean };

const CHANNELS = ["engineering", "mobile", "announcements", "design"];
const DMS = ["jay", "noah", "liv", "sam"];

const Icon: React.FC<{ label: string; glyph: string; on?: boolean }> = ({ label, glyph, on }) => (
  <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6, color: "#F3E9F3", fontSize: 15, fontWeight: 600 }}>
    <div style={{ width: 46, height: 46, borderRadius: 12, display: "flex", alignItems: "center", justifyContent: "center", fontSize: 24, background: on ? "rgba(255,255,255,0.2)" : undefined }}>{glyph}</div>
    {label}
  </div>
);

/** A team chat in the familiar three-column layout, drawn from scratch. */
export const Chat: React.FC<{ box: Box; t: number; channel: string; dm?: boolean; msgs: ChatMsg[]; draft?: React.ReactNode; scale?: number }> = ({ box, t, channel, dm, msgs, draft }) => {
  const s = box.w / 1840; // drawn at 1840 wide, scaled to the box
  const H = box.h / s;
  return (
    <div style={{ position: "absolute", left: box.x, top: box.y, width: 1840, height: H, transform: `scale(${s})`, transformOrigin: "0 0", borderRadius: 20, overflow: "hidden", background: k.purple, boxShadow: "0 40px 90px rgba(6,24,20,0.45)", fontFamily: sans }}>
      {/* Title bar */}
      <div style={{ height: 70, display: "flex", alignItems: "center", gap: 30, padding: "0 26px", color: "#E9DCEA" }}>
        <div style={{ display: "flex", gap: 9 }}>
          {["#FF5F57", "#FEBC2E", "#28C840"].map((c) => <div key={c} style={{ width: 16, height: 16, borderRadius: 8, background: c }} />)}
        </div>
        <div style={{ fontSize: 28, marginLeft: 40, letterSpacing: 18 }}>← → ◷</div>
        <div style={{ flex: 1, height: 42, borderRadius: 10, background: "rgba(255,255,255,0.16)", display: "flex", alignItems: "center", padding: "0 18px", fontSize: 22, color: "#F2E6F2", maxWidth: 1060 }}>⌕ Search Finch</div>
      </div>
      <div style={{ display: "flex", height: H - 70 }}>
        {/* Rail */}
        <div style={{ width: 96, display: "flex", flexDirection: "column", alignItems: "center", gap: 26, paddingTop: 10 }}>
          <div style={{ width: 54, height: 54, borderRadius: 14, background: "#F4B860", color: "#3E1741", fontWeight: 900, fontSize: 30, display: "flex", alignItems: "center", justifyContent: "center" }}>F</div>
          <Icon label="Home" glyph="⌂" on={!dm} />
          <Icon label="DMs" glyph="◉" on={dm} />
          <Icon label="Activity" glyph="♧" />
          <Icon label="Later" glyph="▱" />
          <div style={{ flex: 1 }} />
          <div style={{ marginBottom: 22 }}><Face who="sam" size={52} /></div>
        </div>
        {/* Sidebar */}
        <div style={{ width: 330, color: "#E4D4E5", fontSize: 25, paddingTop: 6 }}>
          <div style={{ padding: "0 24px 22px", fontSize: 32, fontWeight: 800, color: "#fff" }}>Finch ⌄</div>
          <div style={{ padding: "6px 24px", fontSize: 23, fontWeight: 600 }}>⌄ Channels</div>
          {CHANNELS.map((c) => (
            <div key={c} style={{ margin: "2px 12px", padding: "6px 16px", borderRadius: 8, background: !dm && c === channel ? "#F7EEF7" : undefined, color: !dm && c === channel ? k.purpleDark : undefined, fontWeight: !dm && c === channel ? 700 : 400 }}># {c}</div>
          ))}
          <div style={{ padding: "26px 24px 6px", fontSize: 23, fontWeight: 600 }}>⌄ Direct messages</div>
          {DMS.map((p) => (
            <div key={p} style={{ margin: "2px 12px", padding: "6px 14px", borderRadius: 8, display: "flex", alignItems: "center", gap: 14, background: dm && p === channel ? "#F7EEF7" : undefined, color: dm && p === channel ? k.purpleDark : undefined }}>
              <Face who={p} size={34} />
              {NAMES[p]}
            </div>
          ))}
        </div>
        {/* Conversation */}
        <div style={{ flex: 1, margin: "0 12px 12px 0", background: "#fff", borderRadius: 14, display: "flex", flexDirection: "column", overflow: "hidden" }}>
          <div style={{ padding: "22px 34px 0", borderBottom: "1px solid #E6E1E6" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 14, fontSize: 34, fontWeight: 800, color: "#1D1C1D" }}>
              {dm ? <><Face who={channel} size={42} /> {NAMES[channel]}</> : <># {channel}</>}
              <div style={{ flex: 1 }} />
              <span style={{ fontSize: 24, color: "#555", fontWeight: 400, letterSpacing: 20 }}>⌕ ⋯</span>
            </div>
            <div style={{ display: "flex", gap: 34, fontSize: 23, color: "#555", marginTop: 16 }}>
              <span style={{ color: "#1D1C1D", fontWeight: 700, borderBottom: `3px solid ${k.purple}`, paddingBottom: 10 }}>Messages</span>
              <span>+ Canvas</span>
              <span>Files</span>
              <span>+</span>
            </div>
          </div>
          <div style={{ display: "flex", justifyContent: "center", marginTop: -1 }}>
            <div style={{ marginTop: 14, padding: "5px 18px", border: "1px solid #DDD", borderRadius: 20, fontSize: 19, fontWeight: 700, color: "#333" }}>Today ⌄</div>
          </div>
          <div style={{ flex: 1, padding: "16px 34px 0" }}>
            {msgs.map((m, i) =>
              t >= m.at ? (
                <div key={i} style={{ display: "flex", gap: 18, marginBottom: 30, ...appear(t, m.at, 0.4, 14), opacity: (m.faded ? 0.45 : 1) * (appear(t, m.at, 0.4).opacity as number) }}>
                  <Face who={m.who} size={54} />
                  <div>
                    <div style={{ display: "flex", alignItems: "baseline", gap: 14 }}>
                      <span style={{ fontWeight: 800, fontSize: 28, color: "#1D1C1D" }}>{NAMES[m.who]}</span>
                      <span style={{ fontSize: 19, color: "#666" }}>{m.time}</span>
                    </div>
                    <div style={{ fontSize: 29, color: "#1D1C1D", marginTop: 4, lineHeight: 1.35 }}>{m.text}</div>
                    {m.link && <div style={{ marginTop: 10, paddingLeft: 16, borderLeft: "4px solid #DDD", fontSize: 26, color: "#1264A3", fontWeight: 600 }}>{m.link}</div>}
                    {m.react && (
                      <div style={{ display: "inline-flex", marginTop: 8, padding: "3px 12px", borderRadius: 14, background: "#EEF4FB", border: "1px solid #B9D3EE", fontSize: 20, color: "#1264A3", ...appear(t, m.at + 0.9, 0.3, 0) }}>{m.react}</div>
                    )}
                  </div>
                </div>
              ) : null,
            )}
          </div>
          {/* Composer */}
          <div style={{ margin: "0 22px 22px", border: "1px solid #CFCACF", borderRadius: 12, padding: "14px 20px", fontSize: 22, color: "#666" }}>
            <div style={{ letterSpacing: 10, fontWeight: 700, color: "#555" }}>B I U S | ↗ ≡ ‹/›</div>
            <div style={{ margin: "14px 0", fontSize: 26, color: draft ? "#1D1C1D" : "#8A868A", minHeight: 34 }}>{draft ?? `Message ${dm ? NAMES[channel] : `#${channel}`}`}</div>
            <div style={{ display: "flex", letterSpacing: 10 }}>+ Aa ☺ @ | ▷<div style={{ flex: 1 }} />➤ ⌄</div>
          </div>
        </div>
      </div>
    </div>
  );
};
