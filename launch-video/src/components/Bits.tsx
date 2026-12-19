import React from "react";
import { AbsoluteFill, Img, interpolate, staticFile, useCurrentFrame } from "remotion";
import { easeInOut, easeOut, fadeWindow, progress } from "../anim";
import type { Timeline } from "../timeline";
import { color, font, shadow } from "../theme";

/** Shows children between two absolute frames with a soft fade and lift. */
export const Scene: React.FC<{ from: number; to: number; fade?: number; children: React.ReactNode; lift?: boolean }> = ({
  from,
  to,
  fade = 10,
  lift = true,
  children,
}) => {
  const frame = useCurrentFrame();
  if (frame < from - 1 || frame > to + 1) return null;
  const o = fadeWindow(frame, from, to, fade);
  return (
    <AbsoluteFill
      style={{
        opacity: o,
        scale: lift ? interpolate(o, [0, 1], [0.985, 1]) : undefined,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};

/** Interpolates scale and pan between keyframes; the camera moves, not the UI. */
export const Camera: React.FC<{
  keys: { at: number; scale: number; x?: number; y?: number }[];
  children: React.ReactNode;
}> = ({ keys, children }) => {
  const frame = useCurrentFrame();
  const at = keys.map((k) => k.at);
  const opts = { extrapolateLeft: "clamp" as const, extrapolateRight: "clamp" as const, easing: easeInOut };
  const scale = keys.length > 1 ? interpolate(frame, at, keys.map((k) => k.scale), opts) : keys[0].scale;
  const x = keys.length > 1 ? interpolate(frame, at, keys.map((k) => k.x ?? 0), opts) : keys[0].x ?? 0;
  const y = keys.length > 1 ? interpolate(frame, at, keys.map((k) => k.y ?? 0), opts) : keys[0].y ?? 0;
  return <AbsoluteFill style={{ scale, translate: `${x}px ${y}px` }}>{children}</AbsoluteFill>;
};

/** Warm paper background with a faint grid, like a sketchbook. */
export const Paper: React.FC<{ tone?: string }> = ({ tone = color.paper }) => (
  <AbsoluteFill
    style={{
      background: tone,
      backgroundImage: "radial-gradient(rgba(32,36,38,0.07) 1.2px, transparent 1.2px)",
      backgroundSize: "34px 34px",
    }}
  />
);

/** Sentence captions from the narration timings. */
export const Captions: React.FC<{ timeline: Timeline; bottom?: number; fontSize?: number; maxWidth?: number }> = ({
  timeline,
  bottom = 54,
  fontSize = 34,
  maxWidth = 1300,
}) => {
  const frame = useCurrentFrame();
  const all = timeline.list.flatMap((c) => c.sentences);
  const current = all.find((s) => frame >= s.from - 3 && frame <= s.to + 6);
  if (!current) return null;
  const o = Math.min(progress(frame, current.from - 3, 5), 1 - progress(frame, current.to + 2, 4));
  return (
    <AbsoluteFill style={{ justifyContent: "flex-end", alignItems: "center", paddingBottom: bottom, pointerEvents: "none" }}>
      <div
        style={{
          maxWidth,
          opacity: o,
          background: "rgba(32, 36, 38, 0.86)",
          color: "#FFFDF8",
          fontFamily: font.sans,
          fontWeight: 600,
          fontSize,
          lineHeight: 1.3,
          padding: `${fontSize * 0.32}px ${fontSize * 0.7}px`,
          borderRadius: fontSize * 0.45,
          textAlign: "center",
        }}
      >
        {current.text}
      </div>
    </AbsoluteFill>
  );
};

export const Squirrel: React.FC<{ size: number; style?: React.CSSProperties }> = ({ size, style }) => (
  <Img src={staticFile("brand/twiggle.svg")} style={{ width: size, height: size * (88 / 132), ...style }} />
);

export const Wordmark: React.FC<{ size: number; color?: string }> = ({ size, color: c = color.ink }) => (
  <div style={{ fontFamily: font.mono, fontWeight: 700, fontSize: size, color: c, letterSpacing: -size * 0.02 }}>twiggle</div>
);

/** A teammate's message dropping in: the interruption. */
export const Notification: React.FC<{ at: number; name: string; text: string; width?: number; fontSize?: number }> = ({
  at,
  name,
  text,
  width = 560,
  fontSize = 24,
}) => {
  const frame = useCurrentFrame();
  const p = progress(frame, at, 16);
  if (frame < at) return null;
  return (
    <div
      style={{
        width,
        opacity: p,
        translate: `0 ${(1 - p) * -40}px`,
        background: color.card,
        borderRadius: 20,
        boxShadow: shadow,
        border: `1px solid ${color.line}`,
        padding: "20px 24px",
        display: "flex",
        gap: 18,
        fontFamily: font.sans,
      }}
    >
      <div
        style={{
          width: fontSize * 2.1,
          height: fontSize * 2.1,
          borderRadius: "50%",
          background: color.orange,
          color: color.ink,
          display: "grid",
          placeItems: "center",
          fontWeight: 800,
          fontSize: fontSize * 0.95,
          flexShrink: 0,
        }}
      >
        {name[0]}
      </div>
      <div>
        <div style={{ fontWeight: 700, fontSize: fontSize * 0.8, color: color.inkSoft }}>
          {name} <span style={{ color: color.alert }}>· bug report</span>
        </div>
        <div style={{ fontSize, color: color.ink, lineHeight: 1.35, marginTop: 4 }}>{text}</div>
      </div>
    </div>
  );
};

/**
 * Git branches as twigs: main runs across, each task grows up from it and
 * ends in a leaf, like the squirrel's twig.
 */
export const BranchDiagram: React.FC<{
  at: number;
  branches: { name: string; detail?: string; at: number }[];
  width: number;
  mainLabel: string;
  mainDetail?: string;
  fontSize?: number;
}> = ({ at, branches, width, mainLabel, mainDetail, fontSize = 24 }) => {
  const frame = useCurrentFrame();
  const trunk = progress(frame, at, 24, easeOut);
  const spacing = 128;
  const height = 120 + branches.length * spacing;
  const trunkY = height - 60;
  const startX = 40;
  return (
    <div style={{ position: "relative", width, height }}>
      <svg width={width} height={height} style={{ position: "absolute", inset: 0, overflow: "visible" }}>
        <line x1={startX} y1={trunkY} x2={startX + (width - 80) * trunk} y2={trunkY} stroke={color.bark} strokeWidth={12} strokeLinecap="round" />
        {branches.map((b, i) => {
          const g = progress(frame, b.at, 20, easeOut);
          const bx = startX + 120 + i * 70;
          const top = trunkY - spacing * (i + 1);
          const path = `M ${bx} ${trunkY} L ${bx} ${top + 30} Q ${bx} ${top} ${bx + 30} ${top} L ${bx + 140} ${top}`;
          return (
            <g key={b.name}>
              <path d={path} fill="none" stroke={color.bark} strokeWidth={9} strokeLinecap="round" pathLength={1} strokeDasharray={1} strokeDashoffset={1 - g} />
              <rect
                x={bx + 140}
                y={top - 17}
                width={34}
                height={34}
                rx={6}
                fill={color.leaf}
                stroke={color.ink}
                strokeWidth={4}
                style={{ scale: `${progress(frame, b.at + 14, 10)}`, transformOrigin: `${bx + 157}px ${top}px`, transformBox: "view-box" }}
              />
            </g>
          );
        })}
      </svg>
      {branches.map((b, i) => {
        const o = progress(frame, b.at + 16, 12);
        const top = trunkY - spacing * (i + 1);
        return (
          <div
            key={b.name}
            style={{ position: "absolute", left: startX + 120 + i * 70 + 196, top: top - fontSize * 0.9, opacity: o, translate: `${(1 - o) * -12}px 0` }}
          >
            <div style={{ fontFamily: font.mono, fontWeight: 700, fontSize, color: color.ink }}>{b.name}</div>
            {b.detail ? <div style={{ fontFamily: font.mono, fontSize: fontSize * 0.72, color: color.inkSoft, marginTop: 4 }}>{b.detail}</div> : null}
          </div>
        );
      })}
      <div style={{ position: "absolute", left: startX, top: trunkY + 22, opacity: trunk, fontFamily: font.mono }}>
        <span style={{ fontWeight: 700, fontSize, color: color.ink }}>{mainLabel}</span>
        {mainDetail ? <span style={{ fontSize: fontSize * 0.72, color: color.inkSoft, marginLeft: 14 }}>{mainDetail}</span> : null}
      </div>
    </div>
  );
};

/** A browser frame around a real Playwright screenshot. */
export const Browser: React.FC<{ src: string; url: string; width: number; style?: React.CSSProperties; children?: React.ReactNode }> = ({
  src,
  url,
  width,
  style,
  children,
}) => {
  const height = width * (800 / 1280);
  return (
    <div style={{ position: "absolute", width, borderRadius: 16, overflow: "hidden", boxShadow: shadow, background: color.card, border: `1px solid ${color.line}`, ...style }}>
      <div style={{ height: 48, background: "#EFE8DC", display: "flex", alignItems: "center", padding: "0 18px", gap: 8 }}>
        {[0, 1, 2].map((i) => (
          <div key={i} style={{ width: 12, height: 12, borderRadius: 6, background: "#D9CFBF" }} />
        ))}
        <div style={{ marginLeft: 18, flex: 1, height: 30, borderRadius: 8, background: color.card, fontFamily: font.mono, fontSize: 16, color: color.inkSoft, display: "flex", alignItems: "center", padding: "0 14px" }}>
          {url}
        </div>
      </div>
      <div style={{ position: "relative", width, height }}>
        <Img src={staticFile(src)} style={{ width, height, display: "block" }} />
        {children}
      </div>
    </div>
  );
};

/** A pointer that glides between points and taps on clicks. */
export const Cursor: React.FC<{ path: { at: number; x: number; y: number; click?: boolean }[]; size?: number; hideAfter?: number }> = ({ path, size = 34, hideAfter }) => {
  const frame = useCurrentFrame();
  if (frame < path[0].at - 8) return null;
  const fadeOut = hideAfter === undefined ? 1 : 1 - progress(frame, hideAfter, 10);
  const at = path.map((p) => p.at);
  const opts = { extrapolateLeft: "clamp" as const, extrapolateRight: "clamp" as const, easing: easeInOut };
  const x = path.length > 1 ? interpolate(frame, at, path.map((p) => p.x), opts) : path[0].x;
  const y = path.length > 1 ? interpolate(frame, at, path.map((p) => p.y), opts) : path[0].y;
  const click = path.find((p) => p.click && frame >= p.at && frame < p.at + 12);
  const press = click ? interpolate(frame - click.at, [0, 4, 12], [1, 0.86, 1]) : 1;
  const ring = click ? progress(frame, click.at, 12) : 0;
  return (
    <div style={{ position: "absolute", left: x, top: y, pointerEvents: "none", opacity: progress(frame, path[0].at - 8, 8) * fadeOut }}>
      {click ? (
        <div style={{ position: "absolute", left: -24, top: -24, width: 48, height: 48, borderRadius: "50%", border: `3px solid ${color.orange}`, opacity: 1 - ring, scale: `${0.4 + ring}` }} />
      ) : null}
      <svg width={size} height={size} viewBox="0 0 24 24" style={{ scale: `${press}`, transformOrigin: "0 0", filter: "drop-shadow(0 3px 4px rgba(0,0,0,0.25))" }}>
        <path d="M3 2 L3 19 L7.5 14.8 L10.6 21.5 L13.4 20.2 L10.4 13.7 L16.5 13.4 Z" fill={color.ink} stroke="#fff" strokeWidth={1.4} strokeLinejoin="round" />
      </svg>
    </div>
  );
};

/** Big kinetic headline words. */
export const Headline: React.FC<{ at: number; text: string; size: number; color?: string; weight?: number }> = ({
  at,
  text,
  size,
  color: c = color.ink,
  weight = 750,
}) => {
  const frame = useCurrentFrame();
  const p = progress(frame, at, 14);
  return (
    <div
      style={{
        opacity: p,
        translate: `0 ${(1 - p) * 24}px`,
        fontFamily: font.sans,
        fontWeight: weight,
        fontSize: size,
        letterSpacing: -size * 0.03,
        color: c,
        lineHeight: 1.05,
      }}
    >
      {text}
    </div>
  );
};
