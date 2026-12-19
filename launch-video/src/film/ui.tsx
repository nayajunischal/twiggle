import React from "react";
import { Easing, interpolate } from "remotion";
import { font } from "../theme";

export const k = {
  panel: "#12181A",
  panel2: "#1A2124",
  edge: "rgba(255,255,255,0.07)",
  text: "#E7E9E4",
  muted: "#8A9490",
  faint: "#5C6663",
  lime: "#BDF27F",
  limeInk: "#15200C",
  limeDark: "#22351C",
  orange: "#F2A46B",
  blue: "#93C9F2",
  purple: "#4E1F52",
  purpleDark: "#3E1741",
};

const curve = Easing.bezier(0.22, 1, 0.36, 1);
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
/** 0 → 1 between `at` and `at + d`, eased. */
export const ease = (t: number, at: number, d = 0.4) => interpolate(t, [at, at + d], [0, 1], { ...clamp, easing: curve });
export const lerp = (a: number, b: number, p: number) => a + (b - a) * p;
/** Text typed from `at` at `cps` characters a second. */
export const typed = (text: string, t: number, at: number, cps = 32) => text.slice(0, Math.max(0, Math.floor((t - at) * cps)));
export const typeEnd = (text: string, at: number, cps = 32) => at + text.length / cps;

/** Fade and rise in. */
export const appear = (t: number, at: number, d = 0.45, rise = 18): React.CSSProperties => {
  const p = ease(t, at, d);
  return { opacity: p, transform: `translateY(${(1 - p) * rise}px)` };
};

/** An original abstract wallpaper: teal ground, soft hills, one pale ribbon. */
export const Wallpaper: React.FC<{ t: number }> = ({ t }) => {
  const drift = Math.sin(t * 0.08) * 18;
  return (
    <svg width={1920} height={1080} viewBox="0 0 1920 1080" style={{ position: "absolute", inset: 0 }}>
      <defs>
        <linearGradient id="sky" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#A9CBC0" />
          <stop offset="0.55" stopColor="#6E9E90" />
          <stop offset="1" stopColor="#2E5C52" />
        </linearGradient>
        <linearGradient id="hill1" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#4F8B76" />
          <stop offset="1" stopColor="#24493F" />
        </linearGradient>
        <linearGradient id="hill2" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#2F6152" />
          <stop offset="1" stopColor="#173A32" />
        </linearGradient>
        <linearGradient id="ribbon" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#E9F1D8" stopOpacity="0.0" />
          <stop offset="0.4" stopColor="#E9F1D8" stopOpacity="0.85" />
          <stop offset="1" stopColor="#E9F1D8" stopOpacity="0.2" />
        </linearGradient>
      </defs>
      <rect width="1920" height="1080" fill="url(#sky)" />
      <path d={`M ${1080 + drift} -20 L ${1260 + drift} -20 L ${820 + drift} 620 L ${700 + drift} 620 Z`} fill="url(#ribbon)" opacity={0.75} />
      <path d={`M -40 ${640 - drift} C 420 ${520 - drift}, 760 ${760 + drift}, 1220 ${600 + drift} S 1820 ${380 - drift}, 1980 ${440 - drift} L 1980 1100 L -40 1100 Z`} fill="url(#hill1)" />
      <path d={`M -40 ${860 + drift} C 520 ${720 + drift}, 980 ${980 - drift}, 1480 ${820 - drift} S 1900 ${700 + drift}, 1980 ${740 + drift} L 1980 1100 L -40 1100 Z`} fill="url(#hill2)" />
    </svg>
  );
};

const Lights: React.FC<{ size?: number }> = ({ size = 15 }) => (
  <div style={{ display: "flex", gap: size * 0.55 }}>
    {["#FF5F57", "#FEBC2E", "#28C840"].map((c) => (
      <div key={c} style={{ width: size, height: size, borderRadius: size, background: c }} />
    ))}
  </div>
);

export type Box = { x: number; y: number; w: number; h: number };

/** A dark app window with a centered title. */
export const Win: React.FC<{ box: Box; title?: string; light?: boolean; bar?: number; style?: React.CSSProperties; children: React.ReactNode }> = ({ box, title, light, bar = 58, style, children }) => (
  <div
    style={{
      position: "absolute", left: box.x, top: box.y, width: box.w, height: box.h, borderRadius: 18, overflow: "hidden",
      background: light ? "#FBF8F2" : k.panel, border: `1px solid ${light ? "rgba(0,0,0,0.08)" : k.edge}`,
      boxShadow: "0 40px 90px rgba(6,24,20,0.45), 0 8px 24px rgba(6,24,20,0.25)", ...style,
    }}
  >
    {title !== undefined && (
      <div style={{ height: bar, display: "flex", alignItems: "center", padding: "0 22px", position: "relative" }}>
        <Lights />
        <div style={{ position: "absolute", left: 0, right: 0, textAlign: "center", fontFamily: font.mono, fontSize: 21, color: light ? "#6B6F70" : "#9AA39F", whiteSpace: "pre" }}>{title}</div>
      </div>
    )}
    <div style={{ position: "relative", height: box.h - (title !== undefined ? bar : 0) }}>{children}</div>
  </div>
);

/** A pointer that glides between keyframes and dips on clicks. */
export const Cursor: React.FC<{ t: number; path: { t: number; x: number; y: number }[]; clicks?: number[]; show?: [number, number] }> = ({ t, path, clicks = [], show }) => {
  if (show && (t < show[0] || t > show[1])) return null;
  let x = path[0].x, y = path[0].y;
  for (let i = 1; i < path.length; i++) {
    const a = path[i - 1], b = path[i];
    if (t >= a.t) {
      const p = interpolate(t, [a.t, b.t], [0, 1], { ...clamp, easing: Easing.inOut(Easing.cubic) });
      x = lerp(a.x, b.x, p);
      y = lerp(a.y, b.y, p);
    }
  }
  let s = 1;
  for (const c of clicks) s = Math.min(s, 1 - 0.18 * Math.max(0, 1 - Math.abs(t - c) / 0.12));
  const fade = show ? Math.min(ease(t, show[0], 0.2), 1 - ease(t, show[1] - 0.2, 0.2)) : 1;
  return (
    <svg width={44} height={52} viewBox="0 0 22 26" style={{ position: "absolute", left: x - 6, top: y - 4, transform: `scale(${s})`, transformOrigin: "6px 4px", opacity: fade, filter: "drop-shadow(0 3px 4px rgba(0,0,0,0.35))", zIndex: 50 }}>
      <path d="M3 2 L3 20 L8 15.5 L11.5 23 L14.5 21.6 L11 14.4 L17.5 14 Z" fill="#111" stroke="#fff" strokeWidth="1.6" strokeLinejoin="round" />
    </svg>
  );
};

/** A small illustrated avatar: background, face and hair. */
export const Face: React.FC<{ who: string; size: number }> = ({ who, size }) => {
  const f = FACES[who];
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" style={{ borderRadius: size * 0.22, flexShrink: 0, display: "block" }}>
      <rect width="40" height="40" fill={f.bg} />
      <path d="M8 40 C9 30, 31 30, 32 40 Z" fill={f.shirt} />
      <rect x="17" y="24" width="6" height="6" fill={f.skin} />
      <ellipse cx="20" cy="19" rx="8" ry="9" fill={f.skin} />
      {f.long ? (
        <path d="M11 20 C10 9, 30 9, 29 20 L30 30 L27 30 L27 17 C24 14, 16 14, 13 17 L13 30 L10 30 Z" fill={f.hair} />
      ) : (
        <path d="M11.5 18 C11 9, 29 9, 28.5 18 C26 13, 14 13, 11.5 18 Z" fill={f.hair} />
      )}
      <circle cx="17" cy="20" r="1" fill="#2B2B2B" />
      <circle cx="23" cy="20" r="1" fill="#2B2B2B" />
      <path d="M17.5 24 Q20 25.6 22.5 24" stroke="#7A4A3A" strokeWidth="1" fill="none" strokeLinecap="round" />
    </svg>
  );
};
const FACES: Record<string, { bg: string; skin: string; hair: string; shirt: string; long?: boolean }> = {
  sam: { bg: "#CFE3D6", skin: "#F1C7A5", hair: "#3B2A24", shirt: "#2F6152", long: true },
  jay: { bg: "#D8DCEF", skin: "#C98E64", hair: "#1F1A17", shirt: "#5468A8" },
  ivy: { bg: "#F2D9C4", skin: "#8D5A3C", hair: "#1E1714", shirt: "#C4643B", long: true },
  noah: { bg: "#DCE5F2", skin: "#F0CFB3", hair: "#6B4A2F", shirt: "#3E5F8A" },
  liv: { bg: "#F4E3B8", skin: "#F3D2B6", hair: "#D8A548", shirt: "#B5525C", long: true },
};
export const NAMES: Record<string, string> = { sam: "Sam Lee", jay: "Jay Patel", ivy: "Ivy Cole", noah: "Noah Kim", liv: "Liv Foster" };

export const Caret: React.FC<{ t: number; color?: string; h?: number }> = ({ t, color = k.text, h = 1 }) => (
  <span style={{ display: "inline-block", width: 3, height: `${h}em`, marginLeft: 2, verticalAlign: "-0.15em", background: color, opacity: Math.floor(t * 2.2) % 2 ? 0 : 1 }} />
);

export const mono = font.mono;
export const sans = font.sans;
