// Turns the script (voiceover/walkthrough.json) and the real recordings
// (rec.json) into lines the video draws. Nothing here invents output: every
// line comes from a recorded command, cut down only by the cue's `show` rule,
// and every cut is marked with ⋮.
import script from "../../voiceover/walkthrough.json";
import recJson from "./rec.json";
import timingJson from "./timings.json";

export type Span = { text: string; bold?: boolean; reverse?: boolean };
export type Screen = { columns: number; rows: Span[][] };
type Step = { cwd: string; cmd: string; out: string; code: number | null };
type McpLog = { tools: string[]; calls: { tool: string; arguments: Record<string, unknown>; result: unknown }[] };
export const rec = recJson as unknown as { steps: Record<string, Step>; screens: Record<string, Screen | McpLog> };
export const screen = (name: string) => rec.screens[name] as Screen;
export const mcpLog = (name: string) => rec.screens[name] as McpLog;

export type Msg = { who: string; text: string; time: string; img?: string; ring?: string };
export type Item = {
  term?: string; run?: string; mcp?: string; call?: number; lane?: number; screen?: string; say?: string; note?: string;
  msg?: Msg; title?: string; sub?: string; end?: boolean; image?: string; label?: string; ring?: string; tone?: string; wide?: boolean;
  compare?: string[][]; explain?: string[]; stop?: number; from?: number; show?: string; hl?: (string | number)[]; rows?: number;
};
export type View = "title" | "term" | "chat" | "lanes" | "compare" | "explain" | "screen" | "browser";
export type Cue = { id: string; view: View; channel?: string; say: string; items: Item[] };
export type Chapter = { id: string; title: string; cues: Cue[] };
export type Person = { name: string; color: string };
type Raw = { people: Record<string, Person>; chapters: Chapter[]; launch: { id: string; title: string; cues: (Partial<Cue> & { id: string; from: string })[] }[] };

const raw = script as unknown as Raw;
export const people = raw.people;
const byId = Object.fromEntries(raw.chapters.flatMap((c) => c.cues.map((q) => [q.id, q])));
export const cuts: Record<"walkthrough" | "launch", Chapter[]> = {
  walkthrough: raw.chapters,
  launch: raw.launch.map((ch) => ({ ...ch, cues: ch.cues.map((q) => ({ ...byId[q.from], ...q }) as Cue) })),
};

export type Timed = { id: string; chapter: number; start: number; dur: number; speech: number;
  voice: { file: string; trim: number } | null; lines: { text: string; start: number; end: number }[] };
export type Timing = { fps: number; total: number; chapters: { id: string; title: string; start: number }[]; cues: Timed[] };
export const timings = timingJson as unknown as Record<"walkthrough" | "launch", Timing>;

/** One drawn line of a terminal or tool result. */
export type Line = { text: string; kind: "prompt" | "cont" | "out" | "err" | "more" | "spans"; cwd?: string; spans?: Span[]; hl?: boolean };

function pick(out: string, show?: string): Line[] {
  const all = out.split("\n");
  const mark = (t: string): Line => ({ text: t, kind: /^twiggle: /.test(t) ? "err" : "out" });
  if (!show) return all.map(mark);
  const [rule, arg] = [show.slice(0, show.indexOf(":")), show.slice(show.indexOf(":") + 1)];
  if (rule === "head") {
    const n = Number(arg);
    return [...all.slice(0, n).map(mark), ...(all.length > n ? [{ text: "⋮", kind: "more" as const }] : [])];
  }
  if (rule === "tail") {
    const n = Number(arg);
    return [...(all.length > n ? [{ text: "⋮", kind: "more" as const }] : []), ...all.slice(-n).map(mark)];
  }
  if (rule === "grep") {
    const re = new RegExp(arg);
    const lines: Line[] = [];
    let skipped = false;
    all.forEach((t) => {
      if (re.test(t)) {
        if (skipped && lines.length) lines.push({ text: "  ⋮", kind: "more" });
        lines.push(mark(t));
        skipped = false;
      } else skipped = true;
    });
    if (skipped) lines.push({ text: "  ⋮", kind: "more" });
    return lines;
  }
  if (rule === "keys") {
    // Keep chosen top-level keys of the JSON reply, in their original order.
    const at = out.indexOf("{");
    const before = all.slice(0, out.slice(0, at).split("\n").length - 1).filter((t) => t.trim());
    const data = JSON.parse(out.slice(at)) as Record<string, unknown>;
    const keys = arg.split(",");
    const shown = Object.keys(data).filter((k) => keys.includes(k));
    const lines: Line[] = before.map(mark);
    lines.push({ text: "{", kind: "out" });
    shown.forEach((k, i) => lines.push({ text: `  "${k}": ${JSON.stringify(data[k])}${i < shown.length - 1 || shown.length < Object.keys(data).length ? "," : ""}`, kind: "out" }));
    if (shown.length < Object.keys(data).length) lines.push({ text: "  ⋮", kind: "more" });
    lines.push({ text: "}", kind: "out" });
    return lines;
  }
  throw new Error(`unknown show rule ${show}`);
}

function highlight(lines: Line[], hl?: (string | number)[]) {
  const res = (hl ?? []).filter((h): h is string => typeof h === "string").map((h) => new RegExp(h));
  return lines.map((l) => (l.kind !== "prompt" && l.kind !== "cont" && res.some((r) => r.test(l.text)) ? { ...l, hl: true } : l));
}

/** A shell command as typed at a prompt, then its recorded output. */
export function commandLines(stepId: string, show?: string, hl?: (string | number)[]): Line[] {
  const s = rec.steps[stepId];
  if (!s) throw new Error(`no recorded step ${stepId}`);
  const typed: Line[] = s.cmd.split("\n").map((t) => (/^\s/.test(t) ? { text: t, kind: "cont" } : { text: t, kind: "prompt", cwd: s.cwd }));
  const out = s.out ? highlight(pick(s.out, show), hl) : [];
  return [...typed, ...out];
}

/** Output only, for an agent's tool block. */
export function outputLines(stepId: string, show?: string, hl?: (string | number)[]) {
  const s = rec.steps[stepId];
  return s.out ? highlight(pick(s.out, show), hl) : [];
}

export function mcpCall(session: string, index: number, show?: string, hl?: (string | number)[]) {
  const call = mcpLog(session).calls[index];
  const result = call.result as Record<string, unknown>;
  // "stdout:RULE" shows the command's own output; otherwise the JSON reply.
  const lines = show?.startsWith("stdout:")
    ? highlight(pick(String(result.stdout ?? "").replace(/\n$/, ""), show.slice(7)), hl)
    : highlight(pick(JSON.stringify(result, null, 2), show), hl);
  const args = { ...call.arguments } as Record<string, unknown>;
  return { tool: call.tool, args: JSON.stringify(args), lines };
}

/** First `rows` rows of a captured terminal screen, blank tail rows dropped. */
export function screenLines(name: string, rows?: number, hl?: (string | number)[]): Line[] {
  const sc = screen(name);
  let list = sc.rows.slice(0, rows ?? sc.rows.length);
  while (list.length && !list[list.length - 1].map((s) => s.text).join("").trim()) list = list.slice(0, -1);
  // Collapse runs of empty rows (curses pads the screen) to a single one.
  list = list.filter((spans, i) => i === 0 || spans.map((s) => s.text).join("").trim() || list[i - 1].map((s) => s.text).join("").trim());
  const res = (hl ?? []).map((h) => (typeof h === "number" ? h : new RegExp(h)));
  return list.map((spans, i) => {
    const text = spans.map((s) => s.text).join("");
    return { text, kind: "spans" as const, spans, hl: res.some((r) => (typeof r === "number" ? r === i : r.test(text))) };
  });
}

/** Word-wrap for proportional text, by an average character width. */
export function wrap(text: string, maxChars: number) {
  const out: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/)) {
    if (line && (line + " " + word).length > maxChars) {
      out.push(line);
      line = word;
    } else line = line ? `${line} ${word}` : word;
  }
  if (line) out.push(line);
  return out;
}
