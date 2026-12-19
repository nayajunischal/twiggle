import React from "react";
import { color, font, shadow } from "../theme";

type Props = {
  title: string;
  dark?: boolean;
  width: number;
  height: number;
  label?: React.ReactNode;
  style?: React.CSSProperties;
  children: React.ReactNode;
};

/** A plain, unbranded app window: three dots, a title, the content. */
export const Window: React.FC<Props> = ({ title, dark, width, height, label, style, children }) => {
  const bar = dark ? color.terminalSurface : "#EFE8DC";
  return (
    <div
      style={{
        position: "absolute",
        width,
        height,
        borderRadius: 18,
        overflow: "hidden",
        background: dark ? color.terminal : color.card,
        boxShadow: shadow,
        border: dark ? "1px solid #3A4143" : `1px solid ${color.line}`,
        display: "flex",
        flexDirection: "column",
        ...style,
      }}
    >
      <div
        style={{
          height: 46,
          flexShrink: 0,
          background: bar,
          display: "flex",
          alignItems: "center",
          padding: "0 18px",
          gap: 8,
          position: "relative",
        }}
      >
        {[0, 1, 2].map((i) => (
          <div key={i} style={{ width: 12, height: 12, borderRadius: 6, background: dark ? "#4A5254" : "#D9CFBF" }} />
        ))}
        <div
          style={{
            position: "absolute",
            left: 0,
            right: 0,
            textAlign: "center",
            fontFamily: font.mono,
            fontSize: 16,
            color: dark ? color.terminalMuted : color.inkSoft,
            pointerEvents: "none",
          }}
        >
          {title}
        </div>
        {label ? <div style={{ marginLeft: "auto", zIndex: 1 }}>{label}</div> : null}
      </div>
      <div style={{ flex: 1, position: "relative", overflow: "hidden" }}>{children}</div>
    </div>
  );
};

/** A small pill naming a branch or folder. */
export const Chip: React.FC<{ tone?: "leaf" | "ink" | "orange" | "teal" | "muted"; children: React.ReactNode; size?: number }> = ({
  tone = "ink",
  children,
  size = 17,
}) => {
  const tones = {
    leaf: { bg: color.leaf, fg: color.ink },
    ink: { bg: color.ink, fg: color.paper },
    orange: { bg: color.orange, fg: color.ink },
    teal: { bg: color.teal, fg: "#fff" },
    muted: { bg: "#E9E1D3", fg: color.ink },
  }[tone];
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 8,
        padding: `${size * 0.3}px ${size * 0.7}px`,
        borderRadius: 999,
        background: tones.bg,
        color: tones.fg,
        fontFamily: font.mono,
        fontWeight: 700,
        fontSize: size,
        whiteSpace: "nowrap",
      }}
    >
      {children}
    </span>
  );
};
