import React from "react";
import { Audio } from "@remotion/media";
import { AbsoluteFill, Easing, Img, interpolate, Sequence, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { font } from "../theme";
import {
  commandLines, cuts, mcpCall, mcpLog, outputLines, screenLines, timings, wrap,
  type Chapter, type Cue, type Item, type Line, type Span, type Timed,
} from "./content";

export type CutName = "walkthrough" | "launch";

const c = {
  bg: "#121516",
  panel: "#1B1F21",
  panelEdge: "#2B3134",
  bar: "#23292B",
  text: "#E8E5DE",
  muted: "#8B9396",
  faint: "#5E676A",
  teal: "#4FC1B0",
  key: "#93C8D6",
  leaf: "#ADFA30",
  orange: "#E79A5C",
  paper: "#F4EFE6",
  ink: "#1F2426",
  inkSoft: "#5D6366",
};

const ease = Easing.bezier(0.22, 1, 0.36, 1);
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
const fadeIn = (t: number, at: number, d = 0.25) => interpolate(t, [at, at + d], [0, 1], { ...clamp, easing: ease });

// Content area, below the chapter bar and above the captions.
const BOX = { x: 80, y: 136, w: 1760, h: 780 };

/** When each item of a cue appears: with its sentence when they line up, else spread out. */
function revealTimes(cue: Cue, timed: Timed) {
  const n = cue.items.length;
  if (n === timed.lines.length && n > 1) return timed.lines.map((l) => timed.start + l.start + 0.1);
  const step = Math.min(2.4, Math.max(0.6, (timed.dur - 1.2) / Math.max(1, n)));
  return cue.items.map((_, k) => timed.start + 0.3 + k * step);
}

type Placed = { item: Item; at: number; cue: Cue };

function chapterItems(chapter: Chapter, timedById: Record<string, Timed>, t: number) {
  const placed: Placed[] = [];
  for (const cue of chapter.cues) {
    const timed = timedById[cue.id];
    if (timed.start > t + 0.001) break;
    revealTimes(cue, timed).forEach((at, k) => placed.push({ item: cue.items[k], at, cue }));
  }
  return placed;
}

const isAgent = (i: Item) => i.run !== undefined || i.mcp !== undefined || i.say !== undefined;
const isTerm = (i: Item) => i.term !== undefined || (i.screen !== undefined && i.rows !== undefined);

/* ───────────────────────────── Terminal ───────────────────────────── */

const TYPE_CPS = 48;
const typeDur = (line: Line[]) => Math.min(1.1, line.filter((l) => l.kind !== "out" && l.kind !== "more" && l.kind !== "err" && l.kind !== "spans").reduce((a, l) => a + l.text.length, 0) / TYPE_CPS);

const keyColor = (text: string) => {
  const m = /^(\s*)("[^"]+":)(.*)$/.exec(text);
  if (!m) return <>{text}</>;
  return (
    <>
      {m[1]}
      <span style={{ color: c.key }}>{m[2]}</span>
      {m[3]}
    </>
  );
};

const LineView: React.FC<{ line: Line; shown?: number; size: number }> = ({ line, shown, size }) => {
  const text = shown === undefined ? line.text : line.text.slice(0, shown);
  if (line.kind === "prompt")
    return (
      <>
        <span style={{ color: c.teal }}>{line.cwd}</span>
        <span style={{ color: c.faint }}> $ </span>
        <span style={{ color: c.text, fontWeight: 700 }}>{text}</span>
      </>
    );
  if (line.kind === "cont") return <span style={{ color: c.text, fontWeight: 700 }}>{text}</span>;
  if (line.kind === "more") return <span style={{ color: c.faint }}>{text}</span>;
  if (line.kind === "err") return <span style={{ color: c.orange }}>{text}</span>;
  if (line.kind === "spans")
    return (
      <>
        {(line.spans as Span[]).map((s, i) => (
          <span key={i} style={{ fontWeight: s.bold ? 700 : 400, background: s.reverse ? c.text : undefined, color: s.reverse ? c.bg : undefined }}>
            {s.text}
          </span>
        ))}
      </>
    );
  return <span style={{ color: c.text, fontSize: size }}>{keyColor(text)}</span>;
};

type Block = { lines: Line[]; at: number; key: string };

/** Lines stack top-down; once they overflow, the view scrolls to keep the newest in sight. */
const Scroller: React.FC<{ blocks: Block[]; t: number; size: number; height: number; gapLines?: number }> = ({ blocks, t, size, height, gapLines = 1 }) => {
  const lh = Math.round(size * 1.48);
  const visible = blocks.filter((b) => t >= b.at);
  // Scroll target after each reveal, eased between targets.
  let total = 0, scroll = 0;
  const tops: number[] = [];
  for (const b of blocks) {
    tops.push(total);
    const next = total + (b.lines.length + gapLines) * lh;
    if (t >= b.at) {
      const target = Math.max(0, next - gapLines * lh - height + 8);
      scroll = scroll + (target - scroll) * interpolate(t, [b.at, b.at + 0.45], [0, 1], { ...clamp, easing: ease });
    }
    total = next;
  }
  return (
    <div style={{ position: "relative", height, overflow: "hidden", fontFamily: font.mono, fontSize: size, lineHeight: `${lh}px`, color: c.text }}>
      <div style={{ position: "absolute", left: 0, right: 0, top: -scroll }}>
        {visible.map((b) => {
          const i = blocks.indexOf(b);
          const typing = typeDur(b.lines);
          const outAt = b.at + typing + 0.15;
          let typed = Math.max(0, (t - b.at) * TYPE_CPS);
          return (
            <div key={b.key} style={{ position: "absolute", top: tops[i], left: 0, right: 0, opacity: fadeIn(t, b.at, 0.12) }}>
              {b.lines.map((line, j) => {
                const isTyped = line.kind === "prompt" || line.kind === "cont";
                let shown: number | undefined;
                if (isTyped) {
                  shown = Math.min(line.text.length, Math.floor(typed));
                  typed -= line.text.length;
                }
                if (isTyped && shown === 0 && j > 0) return null;
                const op = isTyped ? 1 : fadeIn(t, outAt + Math.min(0.3, j * 0.012), 0.18);
                const hl = line.hl ? fadeIn(t, outAt + 0.35, 0.35) : 0;
                return (
                  <div key={j} style={{ position: "absolute", top: j * lh, left: 0, right: 0, height: lh, whiteSpace: "pre", opacity: op }}>
                    {hl > 0 && (
                      <div style={{ position: "absolute", inset: "1px -14px", borderRadius: 6, background: `rgba(173,250,48,${0.13 * hl})`, borderLeft: `4px solid rgba(173,250,48,${hl})` }} />
                    )}
                    <div style={{ position: "relative" }}>
                      <LineView line={line} shown={shown} size={size} />
                    </div>
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
    </div>
  );
};

const Window: React.FC<{ title: string; w: number; h: number; x: number; y: number; light?: boolean; children: React.ReactNode; opacity?: number }> = ({ title, w, h, x, y, light, children, opacity = 1 }) => (
  <div
    style={{
      position: "absolute", left: x, top: y, width: w, height: h, borderRadius: 14, overflow: "hidden", opacity,
      background: light ? c.paper : c.panel, border: `1px solid ${light ? "#D9D1C2" : c.panelEdge}`,
      boxShadow: "0 24px 60px rgba(0,0,0,0.35)",
    }}
  >
    <div style={{ height: 46, display: "flex", alignItems: "center", gap: 9, padding: "0 18px", background: light ? "#EAE3D6" : c.bar, borderBottom: `1px solid ${light ? "#D9D1C2" : c.panelEdge}` }}>
      {[0, 1, 2].map((i) => (
        <div key={i} style={{ width: 13, height: 13, borderRadius: 7, background: light ? "#CFC6B6" : "#3A4245" }} />
      ))}
      <div style={{ marginLeft: 12, fontFamily: font.sans, fontSize: 19, fontWeight: 600, color: light ? c.inkSoft : c.muted }}>{title}</div>
    </div>
    <div style={{ position: "relative", padding: light ? 0 : "20px 28px", height: h - 46 - (light ? 0 : 40) }}>{children}</div>
  </div>
);

function termBlocks(placed: Placed[]): Block[] {
  return placed.filter((p) => isTerm(p.item)).map((p, k) => ({
    key: `${p.cue.id}-${k}`,
    at: p.at,
    lines: p.item.term ? commandLines(p.item.term, p.item.show, p.item.hl) : screenLines(p.item.screen as string, p.item.rows, p.item.hl).slice(p.item.from ?? 0),
  }));
}

const Terminal: React.FC<{ placed: Placed[]; t: number; x: number; y: number; w: number; h: number; size: number }> = ({ placed, t, x, y, w, h, size }) => (
  <Window title="Terminal" x={x} y={y} w={w} h={h}>
    <Scroller blocks={termBlocks(placed)} t={t} size={size} height={h - 46 - 40} />
  </Window>
);

/* ───────────────────────────── Agent panel ───────────────────────────── */

type AgentBlock = { key: string; at: number; height: number; node: (t: number) => React.ReactNode };

function agentBlocks(placed: Placed[], width: number): AgentBlock[] {
  const code = 18, lh = Math.round(code * 1.48), sans = 25, sansLh = 36;
  const codeChars = Math.floor((width - 64) / (code * 0.6));
  return placed.filter((p) => isAgent(p.item)).map((p, k) => {
    const key = `${p.cue.id}-${k}`;
    const it = p.item;
    if (it.say !== undefined) {
      const lines = wrap(it.say, Math.floor((width - 150) / (sans * 0.5)));
      const height = 34 + lines.length * sansLh + 36 + 26;
      return {
        key, at: p.at, height,
        node: () => (
          <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end" }}>
            <div style={{ fontFamily: font.sans, fontSize: 18, fontWeight: 700, color: c.inkSoft, marginBottom: 8, letterSpacing: 0.4 }}>YOU</div>
            <div style={{ background: "#FFFFFF", border: "1px solid #DDD5C6", borderRadius: 16, padding: "18px 24px", fontFamily: font.sans, fontSize: sans, lineHeight: `${sansLh}px`, color: c.ink, whiteSpace: "pre" }}>
              {lines.join("\n")}
            </div>
          </div>
        ),
      };
    }
    let label: string, head: string[], out: Line[];
    if (it.mcp !== undefined) {
      const call = mcpCall(it.mcp, it.show, it.hl);
      label = `Called ${call.tool}`;
      head = wrap(call.args.replace(/,"/g, ', "'), codeChars);
      out = call.lines;
    } else {
      const step = it.run as string;
      label = "Ran a command";
      head = commandLines(step).filter((l) => l.kind === "prompt" || l.kind === "cont").flatMap((l) => wrap(l.kind === "prompt" ? `$ ${l.text}` : l.text, codeChars).map((w, i) => (i ? `  ${w}` : w)));
      out = outputLines(step, it.show, it.hl);
    }
    const lines = [...head, ...out.map((l) => l)];
    const height = 32 + 26 + lines.length * lh + 26;
    return {
      key, at: p.at, height,
      node: (t: number) => (
        <div>
          <div style={{ fontFamily: font.sans, fontSize: 19, fontWeight: 700, color: c.inkSoft, marginBottom: 8, display: "flex", alignItems: "center", gap: 10 }}>
            <div style={{ width: 9, height: 9, borderRadius: 5, background: "#0F8C7E" }} />
            {label}
          </div>
          <div style={{ background: c.panel, borderRadius: 10, padding: "13px 18px", fontFamily: font.mono, fontSize: code, lineHeight: `${lh}px`, whiteSpace: "pre", overflow: "hidden" }}>
            {head.map((h, i) => (
              <div key={`h${i}`} style={{ color: c.text, fontWeight: 700 }}>{h}</div>
            ))}
            {out.map((l, i) => {
              const at = p.at + 0.45 + Math.min(0.3, i * 0.012);
              const hl = l.hl ? fadeIn(t, p.at + 0.9, 0.35) : 0;
              return (
                <div key={i} style={{ position: "relative", opacity: fadeIn(t, at, 0.18) }}>
                  {hl > 0 && <div style={{ position: "absolute", inset: "1px -10px", borderRadius: 5, background: `rgba(173,250,48,${0.13 * hl})`, borderLeft: `4px solid rgba(173,250,48,${hl})` }} />}
                  <div style={{ position: "relative" }}>
                    <LineView line={l} size={code} />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ),
    };
  });
}

const Agent: React.FC<{ placed: Placed[]; t: number; x: number; y: number; w: number; h: number }> = ({ placed, t, x, y, w, h }) => {
  const blocks = agentBlocks(placed, w - 56);
  const inner = h - 46 - 40;
  let total = 0, scroll = 0;
  const tops: number[] = [];
  const gap = 22;
  for (const b of blocks) {
    tops.push(total);
    total += b.height + gap;
    if (t >= b.at) {
      const target = Math.max(0, total - gap - inner);
      scroll += (target - scroll) * interpolate(t, [b.at, b.at + 0.45], [0, 1], { ...clamp, easing: ease });
    }
  }
  return (
    <Window title="Your coding agent" x={x} y={y} w={w} h={h} light>
      <div style={{ position: "absolute", inset: "20px 28px", overflow: "hidden" }}>
        <div style={{ position: "absolute", left: 0, right: 0, top: -scroll }}>
          {blocks.map((b, i) =>
            t >= b.at ? (
              <div key={b.key} style={{ position: "absolute", top: tops[i], left: 0, right: 0, opacity: fadeIn(t, b.at, 0.2), transform: `translateY(${(1 - fadeIn(t, b.at, 0.3)) * 14}px)` }}>
                {b.node(t)}
              </div>
            ) : null,
          )}
        </div>
      </div>
    </Window>
  );
};

/* ───────────────────────────── Other views ───────────────────────────── */

const TitleView: React.FC<{ item: Item; t: number; at: number }> = ({ item, t, at }) => (
  <div style={{ position: "absolute", left: BOX.x, top: BOX.y, width: BOX.w, height: BOX.h, display: "flex", flexDirection: "column", justifyContent: "center", alignItems: "center", gap: 26, opacity: fadeIn(t, at, 0.3) }}>
    <Img src={staticFile("brand/twiggle.svg")} style={{ width: 132, height: 88 }} />
    <div style={{ fontFamily: font.sans, fontSize: 72, fontWeight: 700, color: c.text, letterSpacing: -1.5, textAlign: "center" }}>{item.title}</div>
    {item.sub && <div style={{ fontFamily: font.sans, fontSize: 30, color: c.muted, opacity: fadeIn(t, at + 0.35, 0.3) }}>{item.sub}</div>}
  </div>
);

const CardView: React.FC<{ cue: Cue; times: number[]; t: number }> = ({ cue, times, t }) => {
  const it = cue.items[0];
  const at = times[0];
  const shell = (children: React.ReactNode) => (
    <div style={{ position: "absolute", left: BOX.x, top: BOX.y, width: BOX.w, height: BOX.h, display: "flex", flexDirection: "column", justifyContent: "center", alignItems: "center", gap: 28 }}>
      {children}
    </div>
  );
  if (it.ways)
    return shell(
      <div style={{ display: "flex", gap: 32 }}>
        {it.ways.map((w, i) => (
          <div key={w} style={{ width: 480, height: 260, borderRadius: 16, background: c.panel, border: `1px solid ${c.panelEdge}`, padding: 36, display: "flex", flexDirection: "column", justifyContent: "space-between", opacity: fadeIn(t, at + i * 0.45, 0.3) }}>
            <div style={{ fontFamily: font.mono, fontSize: 30, color: c.leaf, fontWeight: 700 }}>{it.facts ? "✓" : i + 1}</div>
            <div style={{ fontFamily: font.sans, fontSize: 38, fontWeight: 650, color: c.text }}>{w}</div>
          </div>
        ))}
      </div>,
    );
  if (it.tools) {
    const tools = mcpLog(it.tools).tools;
    return shell(
      <>
        <div style={{ fontFamily: font.sans, fontSize: 26, color: c.muted, opacity: fadeIn(t, at, 0.3) }}>Tools your agent gets from twiggle mcp</div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(2, 520px)", gap: "18px 40px" }}>
          {tools.map((name, i) => (
            <div key={name} style={{ fontFamily: font.mono, fontSize: 34, color: c.text, background: c.panel, border: `1px solid ${c.panelEdge}`, borderRadius: 12, padding: "16px 24px", opacity: fadeIn(t, at + 0.25 + i * 0.28, 0.25) }}>
              {name}
            </div>
          ))}
        </div>
      </>,
    );
  }
  return shell(
    <>
      {it.caption && <div style={{ fontFamily: font.sans, fontSize: 26, color: c.muted, opacity: fadeIn(t, at, 0.3) }}>{it.caption}</div>}
      <div style={{ background: c.panel, border: `1px solid ${c.panelEdge}`, borderRadius: 14, padding: "34px 44px", fontFamily: font.mono, fontSize: 34, lineHeight: "50px", color: c.text, whiteSpace: "pre", opacity: fadeIn(t, at + 0.15, 0.3) }}>
        {(it.code as string).split("\n").map((l, i) => (
          <div key={i}>{keyColor(l)}</div>
        ))}
      </div>
    </>,
  );
};

const BrowserView: React.FC<{ cue: Cue; times: number[]; t: number }> = ({ cue, times, t }) => {
  const w = 850, h = 531;
  // Theo's iced latte card, in screenshot CSS pixels (1280 x 800).
  const ring = { x: 441, y: 259, w: 327, h: 236 };
  const s = w / 1280;
  return (
    <div style={{ position: "absolute", left: BOX.x, top: BOX.y, width: BOX.w, height: BOX.h, display: "flex", justifyContent: "center", alignItems: "center", gap: 40 }}>
      {cue.items.map((it, k) => (
        <div key={k} style={{ opacity: fadeIn(t, times[k], 0.3) }}>
          <div style={{ position: "relative", width: w, height: h, borderRadius: 12, overflow: "hidden", border: `1px solid ${c.panelEdge}` }}>
            <Img src={staticFile(`walkthrough/${it.image}`)} style={{ width: w, height: h }} />
            <div style={{ position: "absolute", left: ring.x * s - 6, top: ring.y * s - 6, width: ring.w * s + 12, height: ring.h * s + 12, borderRadius: 14, border: `4px solid ${k === 0 ? c.orange : "#5E9E1E"}`, opacity: fadeIn(t, times[k] + 0.7, 0.3) }} />
          </div>
          <div style={{ marginTop: 18, fontFamily: font.mono, fontSize: 24, color: k === 0 ? c.muted : c.text, textAlign: "center" }}>{it.label}</div>
        </div>
      ))}
    </div>
  );
};

const ScreenView: React.FC<{ cue: Cue; t: number; at: number }> = ({ cue, t, at }) => {
  const it = cue.items[0];
  const lines = screenLines(it.screen as string, undefined, it.hl);
  const size = 24, lh = Math.round(size * 1.48);
  const w = Math.ceil(98 * size * 0.6) + 56, h = lines.length * lh + 46 + 44;
  return (
    <Window title="Terminal — twiggle ui" x={(1920 - w) / 2} y={BOX.y + (BOX.h - h) / 2} w={w} h={h}>
      <div style={{ fontFamily: font.mono, fontSize: size, lineHeight: `${lh}px`, color: c.text }}>
        {lines.map((l, i) => {
          const hl = l.hl ? fadeIn(t, at + 0.5, 0.35) : 0;
          return (
            <div key={i} style={{ position: "relative", height: lh, whiteSpace: "pre" }}>
              {hl > 0 && <div style={{ position: "absolute", inset: "1px -10px", borderRadius: 6, background: `rgba(173,250,48,${0.12 * hl})`, borderLeft: `4px solid rgba(173,250,48,${hl})` }} />}
              <div style={{ position: "relative" }}>
                <LineView line={l} size={size} />
              </div>
            </div>
          );
        })}
      </div>
    </Window>
  );
};

/* ───────────────────────────── Frame ───────────────────────────── */

const ChapterBar: React.FC<{ cut: CutName; chapters: Chapter[]; index: number; t: number; total: number; starts: number[] }> = ({ cut, chapters, index, t, total, starts }) => {
  const ch = chapters[Math.max(0, index)];
  const since = index >= 0 ? t - starts[index] : 0;
  const n = chapters.length;
  return (
    <>
      <div style={{ position: "absolute", left: 80, right: 80, top: 34, height: 44, display: "flex", alignItems: "center", gap: 22 }}>
        <Img src={staticFile("brand/twiggle.svg")} style={{ width: 54, height: 36 }} />
        <div style={{ fontFamily: font.mono, fontWeight: 700, fontSize: 25, color: c.text }}>twiggle</div>
        <div style={{ width: 1, height: 28, background: c.panelEdge }} />
        <div style={{ display: "flex", alignItems: "baseline", gap: 14, opacity: fadeIn(since, 0, 0.3), transform: `translateY(${(1 - fadeIn(since, 0, 0.35)) * 10}px)` }}>
          {cut === "walkthrough" && <div style={{ fontFamily: font.mono, fontSize: 24, color: c.leaf, fontWeight: 700 }}>{ch.id}</div>}
          <div style={{ fontFamily: font.sans, fontSize: 27, fontWeight: 600, color: c.text }}>{ch.title}</div>
        </div>
        <div style={{ flex: 1 }} />
        {cut === "walkthrough" && (
          <div style={{ fontFamily: font.mono, fontSize: 21, color: c.muted }}>
            {ch.id} / {String(n).padStart(2, "0")}
          </div>
        )}
      </div>
      <div style={{ position: "absolute", left: 80, right: 80, top: 96, height: 4, display: "flex", gap: 6 }}>
        {chapters.map((_, i) => {
          const a = starts[i], b = i + 1 < n ? starts[i + 1] : total;
          const fill = interpolate(t, [a, b], [0, 1], clamp);
          return (
            <div key={i} style={{ flex: b - a, background: "#2A3033", borderRadius: 2, overflow: "hidden" }}>
              <div style={{ width: `${fill * 100}%`, height: "100%", background: i === index ? c.leaf : "#7DA83A" }} />
            </div>
          );
        })}
      </div>
    </>
  );
};

const Captions: React.FC<{ timed: Timed[]; t: number }> = ({ timed, t }) => {
  for (const cue of timed) {
    for (const l of cue.lines) {
      const a = cue.start + l.start, b = cue.start + l.end + 0.25;
      if (t >= a && t < b) {
        const op = Math.min(fadeIn(t, a, 0.12), interpolate(t, [b - 0.12, b], [1, 0], clamp));
        return (
          <div style={{ position: "absolute", left: 160, right: 160, top: 944, display: "flex", justifyContent: "center", opacity: op }}>
            <div style={{ fontFamily: font.sans, fontSize: 35, lineHeight: "48px", fontWeight: 500, color: "#F3F0EA", textAlign: "center", textShadow: "0 2px 10px rgba(0,0,0,0.6)", maxWidth: 1500 }}>
              {l.text}
            </div>
          </div>
        );
      }
    }
  }
  return null;
};

export const Walkthrough: React.FC<{ cut: CutName }> = ({ cut }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const chapters = cuts[cut];
  const timing = timings[cut];
  const timedById = Object.fromEntries(timing.cues.map((q) => [q.id, q]));
  const starts = timing.chapters.map((ch) => ch.start);

  // The cue on screen: the last one that has started.
  let current = -1;
  timing.cues.forEach((q, i) => {
    if (t >= q.start - 0.05) current = i;
  });
  const timed = timing.cues[Math.max(0, current)];
  const chIndex = current < 0 ? -1 : timed.chapter;
  const chapter = chapters[Math.max(0, chIndex)];
  const cue = chapter.cues.find((q) => q.id === timed.id) as Cue;
  const times = revealTimes(cue, timed);
  const placed = current < 0 ? [] : chapterItems(chapter, timedById, t);
  // A short cross-fade whenever the layout changes.
  const viewStart = (() => {
    let k = chapter.cues.indexOf(cue);
    while (k > 0 && chapter.cues[k - 1].view === cue.view) k--;
    return timedById[chapter.cues[k].id].start;
  })();
  const enter = current < 0 ? 0 : fadeIn(t, viewStart - 0.05, 0.25);
  const note = cue.items.find((i) => i.note);

  let body: React.ReactNode = null;
  if (current >= 0) {
    if (cue.view === "title") body = <TitleView item={cue.items[0]} t={t} at={times[0]} />;
    else if (cue.view === "card") body = <CardView cue={cue} times={times} t={t} />;
    else if (cue.view === "browser") body = <BrowserView cue={cue} times={times} t={t} />;
    else if (cue.view === "screen") body = <ScreenView cue={cue} t={t} at={times[0]} />;
    else if (cue.view === "term") {
      const top = note ? BOX.y + 70 : BOX.y;
      body = <Terminal placed={placed} t={t} x={BOX.x} y={top} w={BOX.w} h={BOX.y + BOX.h - top} size={23} />;
    } else if (cue.view === "agent") body = <Agent placed={placed} t={t} x={(1920 - 1240) / 2} y={BOX.y} w={1240} h={BOX.h} />;
    else if (cue.view === "split")
      body = (
        <>
          <Agent placed={placed} t={t} x={BOX.x} y={BOX.y} w={860} h={BOX.h} />
          <Terminal placed={placed} t={t} x={BOX.x + 860 + 32} y={BOX.y} w={BOX.w - 860 - 32} h={BOX.h} size={19} />
        </>
      );
  }

  return (
    <AbsoluteFill style={{ background: c.bg }}>
      <ChapterBar cut={cut} chapters={chapters} index={chIndex} t={t} total={timing.total} starts={starts} />
      <AbsoluteFill style={{ opacity: enter, transform: `translateY(${(1 - enter) * 12}px)` }}>{body}</AbsoluteFill>
      {note && (
        <div style={{ position: "absolute", left: BOX.x, top: BOX.y, height: 50, display: "flex", alignItems: "center", gap: 12, padding: "0 22px", borderRadius: 25, background: "#1F2A1A", border: "1px solid #3C5A22", fontFamily: font.mono, fontSize: 24, color: c.leaf, opacity: fadeIn(t, times[cue.items.indexOf(note)], 0.3) }}>
          {note.note}
        </div>
      )}
      <Captions timed={timing.cues} t={t} />
      {timing.cues.map((q) =>
        q.voice ? (
          <Sequence key={q.id} from={Math.round(q.start * fps)} durationInFrames={Math.ceil((q.speech + 0.3) * fps)} layout="none" name={`Voice ${q.id}`}>
            <Audio src={staticFile(q.voice.file)} trimBefore={Math.round(q.voice.trim * fps)} />
          </Sequence>
        ) : null,
      )}
    </AbsoluteFill>
  );
};

export const walkthroughFrames = (cut: CutName) => Math.ceil(timings[cut].total * timings[cut].fps);
