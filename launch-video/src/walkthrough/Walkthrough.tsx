import React from "react";
import { Audio } from "@remotion/media";
import { AbsoluteFill, Easing, Img, interpolate, Sequence, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { font } from "../theme";
import {
  commandLines, cuts, mcpCall, outputLines, people, screenLines, timings, wrap,
  type Chapter, type Cue, type Item, type Line, type Span, type Timed,
} from "./content";

export type CutName = "walkthrough" | "launch";

const c = {
  bg: "#111416",
  panel: "#1A1E20",
  panelEdge: "#2B3134",
  bar: "#22282A",
  text: "#E8E5DE",
  muted: "#8B9396",
  faint: "#5E676A",
  teal: "#4FC1B0",
  key: "#93C8D6",
  leaf: "#ADFA30",
  orange: "#E79A5C",
  red: "#E5675A",
  // Team chat (light)
  chatBg: "#FFFFFF",
  chatSide: "#1D2B30",
  chatSideText: "#B9C6CA",
  chatActive: "#2D7A70",
  chatInk: "#1D1C1D",
  chatSoft: "#616061",
  chatLine: "#E8E8E8",
};

const ease = Easing.bezier(0.22, 1, 0.36, 1);
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
const fadeIn = (t: number, at: number, d = 0.25) => interpolate(t, [at, at + d], [0, 1], { ...clamp, easing: ease });
const BOX = { x: 80, y: 136, w: 1760, h: 780 };
const LANES = [
  { branch: "task/iced-cup", via: "shell" },
  { branch: "task/order-notes", via: "MCP" },
  { branch: "task/long-names", via: "shell" },
];
// Ticket cards in the Finch screenshots, in CSS pixels of a 1280 x 800 page.
const CARDS: Record<string, { x: number; y: number; w: number; h: number }> = {
  maya: { x: 96, y: 275, w: 347, h: 247 },
  theo: { x: 467, y: 275, w: 346, h: 247 },
};

/** When each item of a cue appears: with its sentence when they line up, else spread out. */
function revealTimes(cue: Cue, timed: Timed) {
  const n = cue.items.length;
  // Leave every item time on screen before the cue moves on.
  const latest = timed.start + Math.max(0.3, timed.dur - 1.8);
  if (n === timed.lines.length && n > 1) return timed.lines.map((l) => Math.min(latest, timed.start + l.start + 0.1));
  const step = Math.min(2.2, Math.max(0.5, (timed.dur - 1.0) / Math.max(1, n)));
  return cue.items.map((_, k) => Math.min(latest, timed.start + 0.25 + k * step));
}

type Placed = { item: Item; at: number; cue: Cue };
type Ctx = { cut: CutName; chapters: Chapter[]; flat: { cue: Cue; timed: Timed; chapter: number }[] };

/** Which picture a cue belongs to; consecutive cues with the same key build on one scene. */
const sceneKey = (cue: Cue, chapter: number) =>
  cue.view === "chat" ? `chat:${cue.channel}` : cue.view === "term" || cue.view === "lanes" ? `${cue.view}:${chapter}` : `${cue.view}:${cue.id}`;

/** Items on screen for cue `index`: a chat channel keeps its whole history; other scenes keep their run of cues. */
function scenePlaced(ctx: Ctx, index: number): Placed[] {
  const { cue, chapter } = ctx.flat[index];
  const key = sceneKey(cue, chapter);
  let first = index;
  if (cue.view === "chat") first = 0;
  else while (first > 0 && sceneKey(ctx.flat[first - 1].cue, ctx.flat[first - 1].chapter) === key) first--;
  const placed: Placed[] = [];
  for (let i = first; i <= index; i++) {
    const f = ctx.flat[i];
    if (sceneKey(f.cue, f.chapter) !== key) continue;
    revealTimes(f.cue, f.timed).forEach((at, k) => placed.push({ item: f.cue.items[k], at, cue: f.cue }));
  }
  return placed;
}

/* ───────────────────────────── Text lines ───────────────────────────── */

const TYPE_CPS = 50;
const typedChars = (lines: Line[]) => lines.filter((l) => l.kind === "prompt" || l.kind === "cont").reduce((a, l) => a + l.text.length, 0);
const typeDur = (lines: Line[]) => Math.min(1.0, typedChars(lines) / TYPE_CPS);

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

const LineView: React.FC<{ line: Line; shown?: number }> = ({ line, shown }) => {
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
  if (/^[-+](?![-+])/.test(text)) return <span style={{ color: text.startsWith("+") ? "#8FD694" : "#E59B95" }}>{text}</span>;
  return <span style={{ color: c.text }}>{keyColor(text)}</span>;
};

const Highlight: React.FC<{ amount: number; inset?: string }> = ({ amount, inset = "1px -12px" }) =>
  amount > 0 ? (
    <div style={{ position: "absolute", inset, borderRadius: 6, background: `rgba(173,250,48,${0.13 * amount})`, borderLeft: `4px solid rgba(173,250,48,${amount})` }} />
  ) : null;

/** Smoothly eased scroll that keeps the newest content in view. */
function scrollFor(heights: number[], ats: number[], t: number, view: number) {
  let total = 0, scroll = 0;
  const tops: number[] = [];
  heights.forEach((h, i) => {
    tops.push(total);
    total += h;
    if (t >= ats[i]) {
      const target = Math.max(0, total - view);
      scroll += (target - scroll) * interpolate(t, [ats[i], ats[i] + 0.6], [0, 1], { ...clamp, easing: ease });
    }
  });
  return { tops, scroll };
}

/* ───────────────────────────── Terminal ───────────────────────────── */

type Block = { lines: Line[]; at: number; key: string };

const Scroller: React.FC<{ blocks: Block[]; t: number; size: number; height: number }> = ({ blocks, t, size, height }) => {
  const lh = Math.round(size * 1.48);
  const { tops, scroll } = scrollFor(blocks.map((b) => (b.lines.length + 1) * lh), blocks.map((b) => b.at), t, height + lh - 8);
  return (
    <div style={{ position: "relative", height, overflow: "hidden", fontFamily: font.mono, fontSize: size, lineHeight: `${lh}px`, color: c.text }}>
      <div style={{ position: "absolute", left: 0, right: 0, top: -scroll }}>
        {blocks.map((b, i) => {
          if (t < b.at) return null;
          const outAt = b.at + typeDur(b.lines) + 0.15;
          let typed = Math.max(0, (t - b.at) * TYPE_CPS);
          return (
            <div key={b.key} style={{ position: "absolute", top: tops[i], left: 0, right: 0, opacity: fadeIn(t, b.at, 0.12) }}>
              {b.lines.map((line, j) => {
                const isTyped = line.kind === "prompt" || line.kind === "cont";
                let shown: number | undefined;
                if (isTyped) {
                  shown = Math.min(line.text.length, Math.floor(typed));
                  typed -= line.text.length;
                  if (shown <= 0 && j > 0) return null;
                }
                const op = isTyped ? 1 : fadeIn(t, outAt + Math.min(0.3, j * 0.015), 0.2);
                return (
                  <div key={j} style={{ position: "absolute", top: j * lh, left: 0, right: 0, height: lh, whiteSpace: "pre", opacity: op }}>
                    <Highlight amount={line.hl ? fadeIn(t, outAt + 0.35, 0.4) : 0} />
                    <div style={{ position: "relative" }}>
                      <LineView line={line} shown={shown} />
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

const DarkWindow: React.FC<{ title: string; x: number; y: number; w: number; h: number; children: React.ReactNode }> = ({ title, x, y, w, h, children }) => (
  <div style={{ position: "absolute", left: x, top: y, width: w, height: h, borderRadius: 14, overflow: "hidden", background: c.panel, border: `1px solid ${c.panelEdge}`, boxShadow: "0 30px 70px rgba(0,0,0,0.4)" }}>
    <div style={{ height: 46, display: "flex", alignItems: "center", gap: 9, padding: "0 18px", background: c.bar, borderBottom: `1px solid ${c.panelEdge}` }}>
      {["#E5675A", "#E6B450", "#6CC070"].map((col) => (
        <div key={col} style={{ width: 13, height: 13, borderRadius: 7, background: col, opacity: 0.75 }} />
      ))}
      <div style={{ marginLeft: 12, fontFamily: font.sans, fontSize: 19, fontWeight: 600, color: c.muted }}>{title}</div>
    </div>
    <div style={{ position: "relative", padding: "20px 28px", height: h - 46 - 40 }}>{children}</div>
  </div>
);

const blockLines = (it: Item) =>
  it.term ? commandLines(it.term, it.show, it.hl) : screenLines(it.screen as string, it.rows, it.hl).slice(it.from ?? 0);

const TermScene: React.FC<{ placed: Placed[]; t: number }> = ({ placed, t }) => {
  const blocks = placed.filter((p) => p.item.term || p.item.screen).map((p, k) => ({ key: `${p.cue.id}-${k}`, at: p.at, lines: blockLines(p.item) }));
  const note = [...placed].reverse().find((p) => p.item.note && t >= p.at);
  const top = note ? BOX.y + 72 : BOX.y;
  return (
    <>
      {note && (
        <div style={{ position: "absolute", left: BOX.x, top: BOX.y, height: 50, display: "flex", alignItems: "center", padding: "0 22px", borderRadius: 25, background: "#1F2A1A", border: "1px solid #3C5A22", fontFamily: font.sans, fontWeight: 600, fontSize: 24, color: c.leaf, opacity: fadeIn(t, note.at, 0.3) }}>
          {note.item.note}
        </div>
      )}
      <DarkWindow title="Terminal — Sam's laptop" x={BOX.x} y={top} w={BOX.w} h={BOX.y + BOX.h - top}>
        <Scroller blocks={blocks} t={t} size={23} height={BOX.y + BOX.h - top - 46 - 40} />
      </DarkWindow>
    </>
  );
};

/* ───────────────────────────── Team chat ───────────────────────────── */

const Avatar: React.FC<{ who: string; size: number }> = ({ who, size }) => {
  if (who === "agent")
    return (
      <div style={{ width: size, height: size, borderRadius: size * 0.22, background: "#202426", color: c.leaf, fontFamily: font.mono, fontWeight: 700, fontSize: size * 0.38, display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0 }}>
        {">_"}
      </div>
    );
  const p = people[who];
  const initials = p.name.split(" ").map((w) => w[0]).join("");
  return (
    <div style={{ width: size, height: size, borderRadius: size * 0.22, background: p.color, color: "#fff", fontFamily: font.sans, fontWeight: 700, fontSize: size * 0.4, display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0 }}>
      {initials}
    </div>
  );
};

/** A recorded command or MCP call, as an agent's message attachment. */
function toolBlock(it: Item, width: number, code: number) {
  const lh = Math.round(code * 1.5);
  const chars = Math.floor((width - 36) / (code * 0.6));
  let label: string, head: string[], out: Line[];
  if (it.mcp !== undefined) {
    const call = mcpCall(it.mcp, it.call ?? 0, it.show, it.hl);
    label = `Called ${call.tool}`;
    head = wrap(call.args.replace(/,"/g, ', "').replace(/"receipt":"[^"]*"/, '"receipt":"‹receipt›"'), chars);
    out = call.lines;
  } else {
    label = "Ran a command";
    head = commandLines(it.run as string).filter((l) => l.kind === "prompt" || l.kind === "cont")
      .flatMap((l) => wrap(l.kind === "prompt" ? `$ ${l.text}` : l.text, chars).map((w, i) => (i ? `  ${w}` : w)));
    out = outputLines(it.run as string, it.show, it.hl);
  }
  const height = 30 + 24 + (head.length + out.length) * lh;
  const node = (t: number, at: number) => (
    <div>
      <div style={{ fontFamily: font.sans, fontSize: code + 2, fontWeight: 600, color: c.chatSoft, marginBottom: 6, display: "flex", alignItems: "center", gap: 8 }}>
        <div style={{ width: 8, height: 8, borderRadius: 4, background: "#2D7A70" }} />
        {label}
      </div>
      <div style={{ background: "#1A1E20", borderRadius: 8, padding: "12px 16px", fontFamily: font.mono, fontSize: code, lineHeight: `${lh}px`, whiteSpace: "pre", overflow: "hidden" }}>
        {head.map((h, i) => (
          <div key={`h${i}`} style={{ color: c.text, fontWeight: 700 }}>{h}</div>
        ))}
        {out.map((l, i) => (
          <div key={i} style={{ position: "relative", opacity: fadeIn(t, at + 0.5 + Math.min(0.3, i * 0.015), 0.2) }}>
            <Highlight amount={l.hl ? fadeIn(t, at + 0.95, 0.4) : 0} inset="1px -8px" />
            <div style={{ position: "relative" }}>
              <LineView line={l} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
  return { height, node };
}

type ChatBlock = { key: string; at: number; height: number; node: (t: number) => React.ReactNode };

/** Messages in a chat column. `compact` drops avatars for the narrow agent lanes. */
function chatBlocks(placed: Placed[], width: number, compact: boolean): ChatBlock[] {
  const text = compact ? 22 : 24, tlh = compact ? 31 : 34, code = compact ? 16 : 18, av = compact ? 0 : 46;
  const bodyW = width - (compact ? 0 : av + 16);
  const blocks: ChatBlock[] = [];
  let prevWho = "";
  placed.forEach((p, k) => {
    const it = p.item;
    const who = it.msg ? it.msg.who : it.say !== undefined ? "sam" : it.run || it.mcp ? "agent" : "";
    if (!who) return;
    const grouped = who === prevWho;
    prevWho = who;
    const head = grouped || compact ? 0 : 32;
    let inner = 0;
    let body: (t: number) => React.ReactNode;
    if (it.msg || it.say !== undefined) {
      const words = it.msg ? it.msg.text : (it.say as string);
      const lines = wrap(words, Math.floor(bodyW / (text * 0.5)));
      const img = it.msg?.img;
      inner = lines.length * tlh + (img ? 250 : 0) + (compact ? 22 : 0);
      body = () => (
        <div>
          <div style={{ fontFamily: font.sans, fontSize: text, lineHeight: `${tlh}px`, color: c.chatInk, whiteSpace: "pre", ...(compact ? { background: "#F2F0EC", borderRadius: 10, padding: "11px 14px" } : {}) }}>
            {lines.join("\n")}
          </div>
          {img && <Crop image={img} ring={it.msg?.ring ?? "theo"} />}
        </div>
      );
    } else {
      const tb = toolBlock(it, bodyW, code);
      inner = tb.height;
      body = (t) => tb.node(t, p.at);
    }
    const name = who === "agent" ? "Coding agent" : people[who].name;
    const time = it.msg?.time ?? "";
    blocks.push({
      key: `${p.cue.id}-${k}`,
      at: p.at,
      height: head + inner + (compact ? 16 : 22),
      node: (t) => (
        <div style={{ display: "flex", gap: 16 }}>
          {!compact && (grouped ? <div style={{ width: av, flexShrink: 0 }} /> : <Avatar who={who} size={av} />)}
          <div style={{ flex: 1, minWidth: 0 }}>
            {head > 0 && (
              <div style={{ display: "flex", alignItems: "baseline", gap: 10, height: head }}>
                <span style={{ fontFamily: font.sans, fontWeight: 800, fontSize: 22, color: c.chatInk }}>{name}</span>
                {who === "agent" && <span style={{ fontFamily: font.sans, fontWeight: 700, fontSize: 13, color: c.chatSoft, background: "#EDEDED", borderRadius: 4, padding: "1px 5px" }}>APP</span>}
                <span style={{ fontFamily: font.sans, fontSize: 16, color: c.chatSoft }}>{time}</span>
              </div>
            )}
            {body(t)}
          </div>
        </div>
      ),
    });
  });
  return blocks;
}

const Crop: React.FC<{ image: string; ring: string }> = ({ image, ring }) => {
  const r = CARDS[ring];
  const view = { x: r.x - 40, y: r.y - 20, w: r.w + 80, h: r.h + 40 };
  const s = 230 / view.h;
  return (
    <div style={{ marginTop: 10, width: view.w * s, height: 230, borderRadius: 8, overflow: "hidden", position: "relative", border: "1px solid #DDD" }}>
      <Img src={staticFile(`walkthrough/${image}`)} style={{ position: "absolute", width: 1280 * s, height: 800 * s, left: -view.x * s, top: -view.y * s }} />
      <div style={{ position: "absolute", left: 40 * s - 4, top: 20 * s - 4, width: r.w * s + 8, height: r.h * s + 8, borderRadius: 10, border: `3px solid ${c.red}` }} />
    </div>
  );
};

const ChatColumn: React.FC<{ blocks: ChatBlock[]; t: number; height: number }> = ({ blocks, t, height }) => {
  const { tops, scroll } = scrollFor(blocks.map((b) => b.height), blocks.map((b) => b.at), t, height);
  return (
    <div style={{ position: "relative", height, overflow: "hidden" }}>
      <div style={{ position: "absolute", left: 0, right: 0, top: -scroll }}>
        {blocks.map((b, i) =>
          t >= b.at ? (
            <div key={b.key} style={{ position: "absolute", top: tops[i], left: 0, right: 0, opacity: fadeIn(t, b.at, 0.3), transform: `translateY(${(1 - fadeIn(t, b.at, 0.4)) * 16}px)` }}>
              {b.node(t)}
            </div>
          ) : null,
        )}
      </div>
    </div>
  );
};

const CHANNELS = ["finch-floor", "dev"];
const DMS = ["Jordan Lee", "Coding agent"];

const ChatScene: React.FC<{ cue: Cue; placed: Placed[]; t: number }> = ({ cue, placed, t }) => {
  const ch = cue.channel as string;
  const mine = placed.filter((p) => (p.cue.channel ?? "") === ch);
  const w = 1560, h = BOX.h, side = 300, x = (1920 - w) / 2;
  const blocks = chatBlocks(mine, w - side - 80, false);
  const isDm = !CHANNELS.includes(ch);
  const unread = (name: string) => name !== ch && placed.some((p) => p.cue.channel === name && t >= p.at && t < p.at + 4);
  return (
    <div style={{ position: "absolute", left: x, top: BOX.y, width: w, height: h, borderRadius: 14, overflow: "hidden", display: "flex", background: c.chatBg, boxShadow: "0 30px 70px rgba(0,0,0,0.45)" }}>
      <div style={{ width: side, background: c.chatSide, padding: "26px 0", fontFamily: font.sans, color: c.chatSideText }}>
        <div style={{ padding: "0 24px 22px", fontSize: 25, fontWeight: 800, color: "#fff" }}>Finch Coffee</div>
        <div style={{ padding: "6px 24px", fontSize: 17, fontWeight: 600, opacity: 0.7 }}>Channels</div>
        {CHANNELS.map((n) => (
          <div key={n} style={{ padding: "7px 24px", fontSize: 21, background: n === ch ? c.chatActive : undefined, color: n === ch ? "#fff" : undefined, fontWeight: unread(n) ? 800 : 400 }}># {n}</div>
        ))}
        <div style={{ padding: "18px 24px 6px", fontSize: 17, fontWeight: 600, opacity: 0.7 }}>Direct messages</div>
        {DMS.map((n) => (
          <div key={n} style={{ padding: "7px 24px", fontSize: 21, display: "flex", alignItems: "center", gap: 10, background: n === ch ? c.chatActive : undefined, color: n === ch ? "#fff" : undefined, fontWeight: unread(n) ? 800 : 400 }}>
            <div style={{ width: 10, height: 10, borderRadius: 5, background: n === "Coding agent" ? c.leaf : "#3FB27F" }} />
            {n}
          </div>
        ))}
      </div>
      <div style={{ flex: 1, display: "flex", flexDirection: "column" }}>
        <div style={{ height: 70, borderBottom: `1px solid ${c.chatLine}`, display: "flex", alignItems: "center", padding: "0 30px", gap: 12, fontFamily: font.sans }}>
          <span style={{ fontSize: 25, fontWeight: 800, color: c.chatInk }}>{isDm ? ch : `# ${ch}`}</span>
          {ch === "Coding agent" && <span style={{ fontSize: 14, fontWeight: 700, color: c.chatSoft, background: "#EDEDED", borderRadius: 4, padding: "2px 6px" }}>APP</span>}
          {!isDm && <span style={{ fontSize: 17, color: c.chatSoft }}>Shop floor issues · 6 members</span>}
        </div>
        <div style={{ flex: 1, padding: "22px 40px 0" }}>
          <ChatColumn blocks={blocks} t={t} height={h - 70 - 22 - 90} />
        </div>
        <div style={{ margin: "0 30px 22px", height: 60, border: "1px solid #CFCFCF", borderRadius: 10, display: "flex", alignItems: "center", padding: "0 18px", fontFamily: font.sans, fontSize: 19, color: "#9A9A9A" }}>
          Message {isDm ? ch : `#${ch}`}
        </div>
      </div>
    </div>
  );
};

const LanesScene: React.FC<{ placed: Placed[]; t: number }> = ({ placed, t }) => {
  const gap = 26, w = (BOX.w - 2 * gap) / 3;
  return (
    <>
      {LANES.map((lane, i) => {
        const mine = placed.filter((p) => p.item.lane === i);
        const blocks = chatBlocks(mine, w - 44, true);
        return (
          <div key={i} style={{ position: "absolute", left: BOX.x + i * (w + gap), top: BOX.y, width: w, height: BOX.h, borderRadius: 14, overflow: "hidden", background: c.chatBg, boxShadow: "0 30px 70px rgba(0,0,0,0.45)" }}>
            <div style={{ height: 70, borderBottom: `1px solid ${c.chatLine}`, display: "flex", alignItems: "center", gap: 12, padding: "0 20px" }}>
              <Avatar who="agent" size={38} />
              <div style={{ fontFamily: font.sans }}>
                <div style={{ fontSize: 19, fontWeight: 800, color: c.chatInk }}>Coding agent {i + 1}</div>
                <div style={{ fontFamily: font.mono, fontSize: 15, color: c.chatSoft }}>{lane.branch}</div>
              </div>
              <div style={{ flex: 1 }} />
              <div style={{ fontFamily: font.sans, fontSize: 14, fontWeight: 700, color: "#2D7A70", border: "1px solid #9CCFC7", borderRadius: 12, padding: "3px 10px" }}>via {lane.via}</div>
            </div>
            <div style={{ padding: "18px 22px 0" }}>
              <ChatColumn blocks={blocks} t={t} height={BOX.h - 70 - 30} />
            </div>
          </div>
        );
      })}
    </>
  );
};

/* ───────────────────────────── Cards ───────────────────────────── */

const CompareScene: React.FC<{ cue: Cue; timed: Timed; t: number }> = ({ cue, timed, t }) => {
  const rows = cue.items[0].compare as string[][];
  const at = (k: number) => (timed.lines.length === rows.length + 1 ? timed.start + timed.lines[k + 1].start : timed.start + 0.6 + k * 1.2);
  const cols = "300px 560px 640px";
  return (
    <div style={{ position: "absolute", left: (1920 - 1560) / 2, top: BOX.y + 40, width: 1560, fontFamily: font.sans }}>
      <div style={{ display: "grid", gridTemplateColumns: cols, gap: 30, padding: "0 30px 18px", fontSize: 24, fontWeight: 700, opacity: fadeIn(t, timed.start, 0.4) }}>
        <div />
        <div style={{ color: c.muted }}>Plain git worktree</div>
        <div style={{ color: c.leaf, display: "flex", alignItems: "center", gap: 12 }}>
          <Img src={staticFile("brand/twiggle.svg")} style={{ width: 45, height: 30 }} /> Twiggle
        </div>
      </div>
      {rows.map(([what, plain, tw], k) => {
        const op = fadeIn(t, at(k), 0.4);
        return (
          <div key={what} style={{ display: "grid", gridTemplateColumns: cols, gap: 30, alignItems: "center", padding: "24px 30px", marginBottom: 12, borderRadius: 14, background: c.panel, border: `1px solid ${c.panelEdge}`, opacity: op, transform: `translateY(${(1 - op) * 18}px)` }}>
            <div style={{ fontSize: 24, fontWeight: 700, color: c.text }}>{what}</div>
            <div style={{ fontSize: 26, color: "#C9A39E", display: "flex", gap: 14 }}><span style={{ color: c.red }}>✕</span>{plain}</div>
            <div style={{ fontSize: 28, fontWeight: 650, color: c.text, display: "flex", gap: 14 }}><span style={{ color: c.leaf }}>✓</span>{tw}</div>
          </div>
        );
      })}
    </div>
  );
};

const ExplainScene: React.FC<{ cue: Cue; timed: Timed; t: number }> = ({ cue, timed, t }) => {
  const it = cue.items[0];
  const steps = it.explain as string[];
  const stopAt = timed.start + (timed.lines[1]?.start ?? timed.dur * 0.5);
  const blocked = fadeIn(t, stopAt, 0.5);
  const bw = 440, gap = 120, total = steps.length * bw + (steps.length - 1) * gap, x0 = (1920 - total) / 2, y = BOX.y + 230;
  return (
    <>
      {steps.map((s, i) => {
        const op = fadeIn(t, timed.start + 0.3 + i * 0.9, 0.4);
        const after = i > (it.stop ?? 0);
        const danger = i === steps.length - 1;
        return (
          <React.Fragment key={s}>
            <div style={{ position: "absolute", left: x0 + i * (bw + gap), top: y, width: bw, height: 200, borderRadius: 16, background: c.panel, border: `2px solid ${danger ? c.red : c.panelEdge}`, display: "flex", flexDirection: "column", justifyContent: "center", alignItems: "center", gap: 14, opacity: op * (after ? 1 - 0.65 * blocked : 1), fontFamily: font.sans }}>
              <div style={{ fontSize: 30, fontWeight: 700, color: danger ? "#F2B0A8" : c.text, textAlign: "center", padding: "0 20px" }}>{s}</div>
              {i === 0 && <div style={{ fontFamily: font.mono, fontSize: 20, color: c.orange, background: "#2A2220", borderRadius: 8, padding: "6px 12px" }}>.env  FINCH_ADMIN_TOKEN=••••••</div>}
            </div>
            {i < steps.length - 1 && (
              <div style={{ position: "absolute", left: x0 + i * (bw + gap) + bw + 14, top: y + 84, width: gap - 28, height: 32, opacity: fadeIn(t, timed.start + 0.75 + i * 0.9, 0.3) }}>
                <div style={{ position: "absolute", top: 14, left: 0, right: 14, height: 4, background: c.muted }} />
                <div style={{ position: "absolute", right: 0, top: 6, width: 0, height: 0, borderTop: "10px solid transparent", borderBottom: "10px solid transparent", borderLeft: `16px solid ${c.muted}` }} />
              </div>
            )}
          </React.Fragment>
        );
      })}
      <div style={{ position: "absolute", left: x0 + (it.stop ?? 0) * (bw + gap) + bw + gap / 2 - 50, top: y + 50, width: 100, height: 100, borderRadius: 50, background: c.red, color: "#fff", display: "flex", alignItems: "center", justifyContent: "center", fontSize: 56, fontWeight: 800, fontFamily: font.sans, opacity: blocked, transform: `scale(${0.6 + 0.4 * blocked})`, boxShadow: "0 0 0 10px rgba(229,103,90,0.2)" }}>
        ✕
      </div>
      <div style={{ position: "absolute", left: 0, right: 0, top: y + 290, textAlign: "center", fontFamily: font.sans, fontSize: 34, fontWeight: 650, color: c.text, opacity: blocked }}>
        Twiggle stops the release and names the file.
      </div>
    </>
  );
};

const TitleScene: React.FC<{ item: Item; t: number; at: number }> = ({ item, t, at }) => {
  const op = fadeIn(t, at, 0.5);
  return (
    <div style={{ position: "absolute", left: BOX.x, top: BOX.y, width: BOX.w, height: BOX.h, display: "flex", flexDirection: "column", justifyContent: "center", alignItems: "center", gap: 28, opacity: op, transform: `scale(${0.97 + 0.03 * op})` }}>
      <Img src={staticFile("brand/twiggle.svg")} style={{ width: item.end ? 198 : 132, height: item.end ? 132 : 88 }} />
      {item.end && <div style={{ fontFamily: font.mono, fontWeight: 700, fontSize: 64, color: c.text, marginTop: -6 }}>twiggle</div>}
      <div style={{ fontFamily: font.sans, fontSize: item.end ? 46 : 70, fontWeight: 700, color: item.end ? c.leaf : c.text, letterSpacing: -1.2, textAlign: "center", maxWidth: 1500 }}>{item.title}</div>
      {item.sub && <div style={{ fontFamily: font.sans, fontSize: item.end ? 30 : 46, fontWeight: item.end ? 400 : 650, color: item.end ? c.muted : c.leaf, opacity: fadeIn(t, at + 0.6, 0.5) }}>{item.sub}</div>}
    </div>
  );
};

const BrowserScene: React.FC<{ cue: Cue; times: number[]; t: number }> = ({ cue, times, t }) => {
  const wide = cue.items.length === 1;
  const w = wide ? 1180 : 840, h = (w * 800) / 1280, s = w / 1280;
  return (
    <div style={{ position: "absolute", left: BOX.x, top: BOX.y, width: BOX.w, height: BOX.h, display: "flex", justifyContent: "center", alignItems: "center", gap: 44 }}>
      {cue.items.map((it, k) => {
        const op = fadeIn(t, times[k], 0.4);
        const zoom = 1 + 0.025 * interpolate(t, [times[k], times[k] + 6], [0, 1], clamp);
        return (
          <div key={k} style={{ opacity: op, transform: `translateY(${(1 - op) * 20}px)` }}>
            <div style={{ position: "relative", width: w, height: h, borderRadius: 12, overflow: "hidden", border: `1px solid ${c.panelEdge}`, boxShadow: "0 30px 70px rgba(0,0,0,0.45)" }}>
              <div style={{ position: "absolute", inset: 0, transform: `scale(${zoom})`, transformOrigin: "40% 45%" }}>
                <Img src={staticFile(`walkthrough/${it.image}`)} style={{ width: w, height: h }} />
                {(it.ring ?? "").split(",").filter(Boolean).map((name, j) => {
                  const r = CARDS[name];
                  return (
                    <div key={name} style={{ position: "absolute", left: r.x * s - 6, top: r.y * s - 6, width: r.w * s + 12, height: r.h * s + 12, borderRadius: 14, border: `4px solid ${it.tone === "bad" ? c.red : "#5E9E1E"}`, opacity: fadeIn(t, times[k] + 0.7 + j * 0.4, 0.3) }} />
                  );
                })}
              </div>
            </div>
            <div style={{ marginTop: 18, fontFamily: font.mono, fontSize: 24, color: it.tone === "bad" ? c.muted : c.text, textAlign: "center" }}>{it.label}</div>
          </div>
        );
      })}
    </div>
  );
};

const ScreenScene: React.FC<{ cue: Cue; t: number; at: number }> = ({ cue, t, at }) => {
  const it = cue.items[0];
  const lines = screenLines(it.screen as string, undefined, it.hl);
  const size = 24, lh = Math.round(size * 1.48);
  const w = Math.ceil(98 * size * 0.6) + 56, h = lines.length * lh + 46 + 44;
  return (
    <DarkWindow title="Terminal — twiggle ui" x={(1920 - w) / 2} y={BOX.y + (BOX.h - h) / 2} w={w} h={h}>
      <div style={{ fontFamily: font.mono, fontSize: size, lineHeight: `${lh}px`, color: c.text }}>
        {lines.map((l, i) => (
          <div key={i} style={{ position: "relative", height: lh, whiteSpace: "pre" }}>
            <Highlight amount={l.hl ? fadeIn(t, at + 0.6 + i * 0.08, 0.4) : 0} inset="1px -10px" />
            <div style={{ position: "relative" }}>
              <LineView line={l} />
            </div>
          </div>
        ))}
      </div>
    </DarkWindow>
  );
};

/* ───────────────────────────── Frame ───────────────────────────── */

function Scene({ ctx, index, t }: { ctx: Ctx; index: number; t: number }) {
  const { cue, timed } = ctx.flat[index];
  const times = revealTimes(cue, timed);
  switch (cue.view) {
    case "title":
      return <TitleScene item={cue.items[0]} t={t} at={times[0]} />;
    case "compare":
      return <CompareScene cue={cue} timed={timed} t={t} />;
    case "explain":
      return <ExplainScene cue={cue} timed={timed} t={t} />;
    case "browser":
      return <BrowserScene cue={cue} times={times} t={t} />;
    case "screen":
      return <ScreenScene cue={cue} t={t} at={times[0]} />;
    case "chat":
      return <ChatScene cue={cue} placed={scenePlaced(ctx, index)} t={t} />;
    case "lanes":
      return <LanesScene placed={scenePlaced(ctx, index)} t={t} />;
    default:
      return <TermScene placed={scenePlaced(ctx, index)} t={t} />;
  }
}

const ChapterBar: React.FC<{ cut: CutName; chapters: Chapter[]; index: number; t: number; total: number; starts: number[] }> = ({ cut, chapters, index, t, total, starts }) => {
  const ch = chapters[Math.max(0, index)];
  const since = index >= 0 ? t - starts[index] : 0;
  const n = chapters.length;
  const op = fadeIn(since, 0, 0.45);
  return (
    <>
      <div style={{ position: "absolute", left: 80, right: 80, top: 34, height: 44, display: "flex", alignItems: "center", gap: 22 }}>
        <Img src={staticFile("brand/twiggle.svg")} style={{ width: 54, height: 36 }} />
        <div style={{ fontFamily: font.mono, fontWeight: 700, fontSize: 25, color: c.text }}>twiggle</div>
        <div style={{ width: 1, height: 28, background: c.panelEdge }} />
        <div style={{ display: "flex", alignItems: "baseline", gap: 14, opacity: op, transform: `translateX(${(1 - op) * 14}px)` }}>
          {cut === "walkthrough" && <div style={{ fontFamily: font.mono, fontSize: 24, color: c.leaf, fontWeight: 700 }}>{ch.id}</div>}
          <div style={{ fontFamily: font.sans, fontSize: 27, fontWeight: 600, color: c.text }}>{ch.title}</div>
        </div>
      </div>
      <div style={{ position: "absolute", left: 80, right: 80, top: 96, height: 4, display: "flex", gap: 6 }}>
        {chapters.map((_, i) => {
          const a = starts[i], b = i + 1 < n ? starts[i + 1] : total;
          const fill = interpolate(t, [a, b], [0, 1], clamp);
          return (
            <div key={i} style={{ flex: b - a, background: "#283033", borderRadius: 2, overflow: "hidden" }}>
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
        const op = Math.min(fadeIn(t, a, 0.15), interpolate(t, [b - 0.15, b], [1, 0], clamp));
        return (
          <div style={{ position: "absolute", left: 160, right: 160, top: 942, display: "flex", justifyContent: "center", opacity: op }}>
            <div style={{ fontFamily: font.sans, fontSize: 35, lineHeight: "48px", fontWeight: 500, color: "#F3F0EA", textAlign: "center", textShadow: "0 2px 10px rgba(0,0,0,0.6)", maxWidth: 1500 }}>{l.text}</div>
          </div>
        );
      }
    }
  }
  return null;
};

const FADE = 0.55;

export const Walkthrough: React.FC<{ cut: CutName; music?: number }> = ({ cut, music = 0.1 }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const t = frame / fps;
  const chapters = cuts[cut];
  const timing = timings[cut];
  const timedById = Object.fromEntries(timing.cues.map((q) => [q.id, q]));
  const flat = chapters.flatMap((ch, ci) => ch.cues.map((cue) => ({ cue, timed: timedById[cue.id], chapter: ci })));
  const ctx: Ctx = { cut, chapters, flat };
  const starts = timing.chapters.map((ch) => ch.start);

  let current = -1;
  flat.forEach((f, i) => {
    if (t >= f.timed.start - 0.3) current = i;
  });
  const cur = flat[Math.max(0, current)];
  const key = (i: number) => sceneKey(flat[i].cue, flat[i].chapter);
  // Where the current scene began, and the scene before it, for a cross-fade.
  let sceneStart = Math.max(0, current);
  while (sceneStart > 0 && key(sceneStart - 1) === key(sceneStart) && flat[sceneStart].cue.view !== "chat") sceneStart--;
  if (cur.cue.view === "chat") {
    sceneStart = Math.max(0, current);
    while (sceneStart > 0 && key(sceneStart - 1) === key(sceneStart)) sceneStart--;
  }
  const begin = flat[sceneStart].timed.start - 0.3;
  const p = current < 0 ? 0 : interpolate(t, [begin, begin + FADE], [0, 1], { ...clamp, easing: Easing.inOut(Easing.cubic) });
  const prev = sceneStart > 0 ? sceneStart - 1 : -1;
  const prevEnd = prev >= 0 ? flat[prev].timed.start + flat[prev].timed.dur : 0;

  // Music bed: low, dipping further under narration.
  const speaking = timing.cues.map((q) => [q.start, q.start + q.speech] as const);
  const musicVolume = (f: number) => {
    const s = f / fps;
    let duck = 0;
    for (const [a, b] of speaking) duck = Math.max(duck, interpolate(s, [a - 0.3, a, b, b + 0.4], [0, 1, 1, 0], clamp));
    const edges = interpolate(f, [0, fps * 1.5, durationInFrames - fps * 3, durationInFrames - 1], [0, 1, 1, 0], clamp);
    return music * (1 - 0.45 * duck) * edges;
  };

  return (
    <AbsoluteFill style={{ background: `radial-gradient(1400px 900px at 50% 40%, #182024 0%, ${c.bg} 70%)` }}>
      <ChapterBar cut={cut} chapters={chapters} index={current < 0 ? -1 : cur.chapter} t={t} total={timing.total} starts={starts} />
      {prev >= 0 && p < 1 && (
        <AbsoluteFill style={{ opacity: 1 - p, transform: `scale(${1 - 0.02 * p})`, filter: `blur(${4 * p}px)` }}>
          <Scene ctx={ctx} index={prev} t={Math.min(t, prevEnd)} />
        </AbsoluteFill>
      )}
      {current >= 0 && (
        <AbsoluteFill style={{ opacity: p, transform: `scale(${1.02 - 0.02 * p})`, filter: p < 1 ? `blur(${4 * (1 - p)}px)` : undefined }}>
          <Scene ctx={ctx} index={current} t={t} />
        </AbsoluteFill>
      )}
      <Captions timed={timing.cues} t={t} />
      <Audio src={staticFile(cut === "launch" ? "audio/music.wav" : "audio/music-demo.ogg")} volume={musicVolume} />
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
