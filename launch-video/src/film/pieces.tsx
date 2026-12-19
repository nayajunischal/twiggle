import React from "react";
import { appear, Box, Caret, ease, k, lerp, mono, sans, typed, Win } from "./ui";

/* ───────────── Code editor with kiosk.css ───────────── */

export type CodeLine = { n: number; text: React.ReactNode; hl?: boolean };

export const Editor: React.FC<{ box: Box; lines: CodeLine[]; size?: number }> = ({ box, lines, size = 42 }) => (
  <Win box={box} title={"kiosk.css   —   finch"}>
    <div style={{ padding: `${size * 0.7}px 0`, fontFamily: mono, fontSize: size, color: k.text }}>
      <div style={{ padding: `0 ${size * 0.6}px`, marginBottom: size * 0.8 }}>
        <span style={{ color: k.orange, marginRight: size }}>M</span>
        <span style={{ color: k.orange }}>kiosk.css</span>
      </div>
      {lines.map((l) => (
        <div key={l.n} style={{ display: "flex", height: size * 1.75, alignItems: "center", margin: `0 ${size * 0.25}px`, padding: `0 ${size * 0.35}px`, borderRadius: 6, background: l.hl ? k.limeDark : undefined, color: l.hl ? k.lime : k.text, whiteSpace: "pre" }}>
          <span style={{ width: size * 1.9, color: l.hl ? k.lime : k.muted }}>{l.n}</span>
          {l.text}
        </div>
      ))}
    </div>
    <div style={{ position: "absolute", left: size * 0.6, bottom: size * 0.8, fontFamily: mono, fontSize: size * 0.7, color: k.lime, whiteSpace: "pre" }}>
      main   •   1 file modified
    </div>
  </Win>
);

/** kiosk.css lines 18–22, with an editable gap and padding. */
export const kioskLines = (gap: React.ReactNode, padding: React.ReactNode, hl: 20 | 21 | 0): CodeLine[] => [
  { n: 18, text: ".menu {" },
  { n: 19, text: "  display: grid;" },
  { n: 20, text: <>{"  gap: "}{gap};</>, hl: hl === 20 },
  { n: 21, text: <>{"  padding: "}{padding};</>, hl: hl === 21 },
  { n: 22, text: "}" },
];

/** A value being retyped: old text, selected, replaced by new. */
export const Retype: React.FC<{ t: number; at: number; from: string; to: string }> = ({ t, at, from, to }) => {
  if (t < at) return <>{from}</>;
  if (t < at + 0.35) return <span style={{ background: "rgba(189,242,127,0.35)" }}>{from}</span>;
  return (
    <>
      {typed(to, t, at + 0.35, 10)}
      {t < at + 1.6 && <Caret t={t} color={k.lime} />}
    </>
  );
};

/* ───────────── Finch kiosk preview ───────────── */

const Cup: React.FC<{ body: string }> = ({ body }) => (
  <svg width={96} height={104} viewBox="0 0 48 52">
    <rect x="9" y="2" width="30" height="6" rx="2" fill="#26211E" />
    <path d="M10 8 L38 8 L35 48 Q34 50 32 50 L16 50 Q14 50 13 48 Z" fill={body} />
    <rect x="11" y="20" width="26" height="16" fill="#F4D9A8" opacity="0.9" />
    <text x="24" y="32.5" textAnchor="middle" fontSize="11" fontWeight="800" fill="#3A2A1F" fontFamily="Inter, sans-serif">F</text>
  </svg>
);

const Bird: React.FC = () => (
  <svg width={56} height={44} viewBox="0 0 56 44">
    <path d="M6 30 C14 12, 30 8, 40 14 L52 10 L46 20 C46 30, 34 38, 20 36 L10 42 L13 34 Z" fill="#2A2420" />
    <circle cx="40" cy="17" r="2" fill="#F6F1E8" />
    <path d="M18 26 C24 22, 32 22, 36 26" stroke="#C9643B" strokeWidth="3" fill="none" />
  </svg>
);

export const Kiosk: React.FC<{ box: Box; gap: number; pad: number }> = ({ box, gap, pad }) => (
  <div style={{ position: "absolute", left: box.x, top: box.y, width: box.w, height: box.h, borderRadius: 22, background: "#F7F1E6", boxShadow: "0 40px 90px rgba(6,24,20,0.45)", padding: "46px 52px", fontFamily: sans, color: "#1E1B18", overflow: "hidden" }}>
    <div style={{ display: "flex", alignItems: "center", gap: 16, fontSize: 42, fontWeight: 700 }}>
      <Bird /> Finch Coffee
    </div>
    <div style={{ fontSize: 66, fontWeight: 800, letterSpacing: -2.5, margin: "28px 0 30px" }}>Order ahead</div>
    <div style={{ display: "flex", gap: gap * 2.2 }}>
      {[
        ["Latte", "$4.00", "#D98A52"],
        ["Flat white", "$5.00", "#9EC3B4"],
      ].map(([name, price, body]) => (
        <div key={name} style={{ width: 400, background: "#FFFDF9", borderRadius: 18, padding: `${pad * 1.6}px ${pad * 1.6}px`, boxShadow: "0 2px 10px rgba(0,0,0,0.05)" }}>
          <div style={{ display: "flex", justifyContent: "center", marginBottom: 18 }}><Cup body={body} /></div>
          <div style={{ fontSize: 36, fontWeight: 600 }}>{name}</div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontFamily: mono, fontSize: 28, color: "#6D655C", marginTop: 8 }}>
            {price}
            <div style={{ width: 52, height: 52, borderRadius: 26, background: "#1E1B18", color: "#fff", fontFamily: sans, fontSize: 36, display: "flex", alignItems: "center", justifyContent: "center" }}>+</div>
          </div>
        </div>
      ))}
    </div>
    <div style={{ marginTop: 40, fontSize: 30, color: "#6D655C", fontWeight: 500 }}>Pick up at  •  Union Station</div>
  </div>
);

/* ───────────── Twiggle dashboard (twiggle ui) ───────────── */

export type Row = { branch: string; owner: string; state: string; hl?: boolean; at?: number };

/** The worktree view of `twiggle ui`, drawn at 1800 × 880 and scaled into its box. */
export const Dashboard: React.FC<{ box: Box; t: number; pool: number; idle: number; rows: Row[]; footer?: string; children?: React.ReactNode; dim?: number }> = ({ box, t, pool, idle, rows, footer, children, dim = 0 }) => {
  const s = box.w / 1800;
  return (
    <div style={{ position: "absolute", left: box.x, top: box.y, width: 1800, height: box.h / s, transform: `scale(${s})`, transformOrigin: "0 0", borderRadius: 26, background: k.panel, boxShadow: "0 40px 90px rgba(6,24,20,0.45)", fontFamily: mono, color: k.text, overflow: "hidden" }}>
      <div style={{ opacity: 1 - dim * 0.7 }}>
        <div style={{ display: "flex", alignItems: "baseline", padding: "52px 56px 0", fontSize: 46 }}>
          <span style={{ color: k.lime, fontWeight: 700, width: 400 }}>{">_ twiggle"}</span>
          <span>finch</span>
          <div style={{ flex: 1 }} />
          <span style={{ color: k.muted, fontSize: 38 }}>watch <span style={{ color: k.lime }}>●</span></span>
        </div>
        <div style={{ display: "flex", gap: 70, padding: "30px 56px 0", fontSize: 38, color: k.muted }}>
          <span style={{ background: "#F2F3EF", color: "#111", padding: "4px 22px", borderRadius: 4 }}>1 Worktrees</span>
          <span style={{ paddingTop: 4 }}>2 Activity</span>
          <span style={{ paddingTop: 4 }}>3 Doctor</span>
          <span style={{ paddingTop: 4 }}>4 Agents</span>
        </div>
        <div style={{ display: "flex", gap: 40, padding: "34px 62px 0", fontSize: 36, color: k.muted, alignItems: "center" }}>
          <span>Pool</span>
          <span style={{ letterSpacing: 2 }}>{"▰".repeat(pool)}{"▱".repeat(8 - pool)}</span>
          <span>{pool}/8</span>
          <span>{idle} idle</span>
        </div>
        <div style={{ display: "flex", padding: "40px 80px 10px", fontSize: 28, color: k.muted }}>
          <span style={{ width: 640 }}>BRANCH</span>
          <span style={{ width: 560 }}>OWNER</span>
          <span>STATE</span>
        </div>
        <div style={{ padding: "0 52px" }}>
          {rows.map((r) => {
            const p = r.at === undefined ? 1 : ease(t, r.at, 0.4);
            if (p <= 0) return null;
            return (
              <div key={r.branch} style={{ display: "flex", height: 68, alignItems: "center", fontSize: 40, padding: "0 28px", borderRadius: 4, background: r.hl ? k.lime : undefined, color: r.hl ? k.limeInk : k.text, opacity: p, transform: `translateX(${(1 - p) * -20}px)` }}>
                <span style={{ width: 0, marginLeft: -26, marginRight: 26 }}>{r.hl ? "›" : ""}</span>
                <span style={{ width: 640 }}>{r.branch}</span>
                <span style={{ width: 560 }}>{r.owner}</span>
                <span style={{ color: r.hl ? k.limeInk : r.state === "protected" || r.state === "reserved" ? k.lime : r.state === "available" ? k.blue : k.text }}>{r.state}</span>
              </div>
            );
          })}
        </div>
        {footer && <div style={{ position: "absolute", left: 62, bottom: 50, fontSize: 32, color: k.muted, whiteSpace: "pre" }}>{footer}</div>}
      </div>
      {children}
    </div>
  );
};

/* ───────────── Agent prompt window ───────────── */

export const Agent: React.FC<{ box: Box; t: number; crumb: string; text: string; at: number; sent: number; cps?: number; size?: number; children?: React.ReactNode }> = ({ box, t, crumb, text, at, sent, cps = 34, size = 40, children }) => {
  const shown = t < sent ? typed(text, t, at, cps) : text;
  const press = ease(t, sent - 0.05, 0.15);
  return (
    <Win box={box} title={"Agent   /   finch"}>
      <div style={{ padding: "20px 46px", fontFamily: mono, fontSize: 26, color: k.muted, whiteSpace: "pre" }}>{crumb}</div>
      <div style={{ margin: "0 40px", minHeight: box.h - 330, background: k.panel2, borderLeft: `5px solid ${k.lime}`, borderRadius: 6, padding: "28px 30px", fontFamily: mono, fontSize: size, lineHeight: 1.6, color: k.text, whiteSpace: "pre-wrap", position: "relative", opacity: t >= sent ? 0.75 : 1 }}>
        {shown}
        {t < sent && <Caret t={t} color={k.text} />}
        <div style={{ position: "absolute", right: 24, bottom: 20, width: 82, height: 50, borderRadius: 8, background: lerp(0, 1, press) > 0.5 ? "#3A4442" : k.lime, color: k.limeInk, display: "flex", alignItems: "center", justifyContent: "center", fontSize: 30, fontWeight: 700 }}>↵</div>
      </div>
      {children}
    </Win>
  );
};

/** A dark card in the style of the dashboard. */
export const Card: React.FC<{ box: Box; style?: React.CSSProperties; children: React.ReactNode }> = ({ box, style, children }) => (
  <div style={{ position: "absolute", left: box.x, top: box.y, width: box.w, height: box.h, borderRadius: 26, background: k.panel, boxShadow: "0 40px 90px rgba(6,24,20,0.45)", padding: "52px 60px", color: k.text, fontFamily: mono, overflow: "hidden", ...style }}>
    {children}
  </div>
);

export const Heading: React.FC<{ color?: string; size?: number; children: React.ReactNode; style?: React.CSSProperties }> = ({ color = k.text, size = 64, children, style }) => (
  <div style={{ fontFamily: sans, fontWeight: 800, fontSize: size, letterSpacing: -size * 0.04, color, ...style }}>{children}</div>
);

export { appear };
