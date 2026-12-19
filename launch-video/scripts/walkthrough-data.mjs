// Builds everything the walkthrough and launch cut need from two inputs:
//   voiceover/walkthrough.json  the script: chapters, cues, what each shows
//   public/walkthrough/         the real recordings (recording/walkthrough.py)
// and, once you have recorded them, public/voice/<cue id>.wav.
//
// Writes src/walkthrough/rec.json (recordings), src/walkthrough/timings.json
// (every cue's start and length, from your recording or, until then, an
// estimate from reading speed), captions/*.srt|vtt and captions/*-chapters.txt.
//
//   node scripts/walkthrough-data.mjs
import fs from "node:fs";
import path from "node:path";

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const script = JSON.parse(fs.readFileSync(path.join(root, "voiceover/walkthrough.json"), "utf8"));
const recDir = path.join(root, "public/walkthrough");
const voiceDir = path.join(root, "public/voice");
const FPS = 30;
const WORDS_PER_SECOND = 2.6; // Unhurried tutorial pace; your recording replaces this.
const GAP = 0.45; // Silence after each cue.
const CHAPTER_GAP = 0.9; // Extra pause before a new chapter.

// ── Recordings ────────────────────────────────────────────────────────────
const rec = { steps: JSON.parse(fs.readFileSync(path.join(recDir, "steps.json"), "utf8")), screens: {} };
for (const f of fs.readdirSync(recDir)) {
  if (f.endsWith(".json") && f !== "steps.json") rec.screens[f.replace(/\.json$/, "")] = JSON.parse(fs.readFileSync(path.join(recDir, f), "utf8"));
}
const outDir = path.join(root, "src/walkthrough");
fs.mkdirSync(outDir, { recursive: true });
fs.writeFileSync(path.join(outDir, "rec.json"), JSON.stringify(rec));

// ── Voice files: length and where the speech starts and ends ──────────────
function wavInfo(file) {
  const b = fs.readFileSync(file);
  if (b.toString("ascii", 0, 4) !== "RIFF" || b.toString("ascii", 8, 12) !== "WAVE") throw new Error(`${file}: not a WAV file`);
  let off = 12, fmt, data;
  while (off + 8 <= b.length) {
    const id = b.toString("ascii", off, off + 4), size = b.readUInt32LE(off + 4);
    if (id === "fmt ") fmt = { format: b.readUInt16LE(off + 8), channels: b.readUInt16LE(off + 10), rate: b.readUInt32LE(off + 12), bits: b.readUInt16LE(off + 22) };
    if (id === "data") data = { start: off + 8, size: Math.min(size, b.length - off - 8) };
    off += 8 + size + (size % 2);
  }
  if (!fmt || !data) throw new Error(`${file}: missing fmt or data`);
  const bytes = fmt.bits / 8, frame = bytes * fmt.channels, n = Math.floor(data.size / frame);
  const sample = (i) => {
    const p = data.start + i * frame;
    if (fmt.format === 3) return bytes === 4 ? b.readFloatLE(p) : b.readDoubleLE(p);
    if (bytes === 2) return b.readInt16LE(p) / 32768;
    if (bytes === 3) return b.readIntLE(p, 3) / 8388608;
    if (bytes === 4) return b.readInt32LE(p) / 2147483648;
    return (b.readUInt8(p) - 128) / 128;
  };
  // Speech bounds: first and last 10 ms window above -42 dBFS, padded a little.
  const win = Math.max(1, Math.round(fmt.rate / 100)), threshold = 10 ** (-42 / 20);
  const loud = (w) => { let m = 0; for (let i = w * win; i < Math.min(n, (w + 1) * win); i++) m = Math.max(m, Math.abs(sample(i))); return m > threshold; };
  const windows = Math.ceil(n / win);
  let first = 0, last = windows - 1;
  while (first < windows && !loud(first)) first++;
  while (last > first && !loud(last)) last--;
  const total = n / fmt.rate;
  const start = Math.max(0, (first * win) / fmt.rate - 0.08);
  const end = Math.min(total, ((last + 1) * win) / fmt.rate + 0.12);
  return { start, end, total };
}

const sentences = (say) => say.split(/(?<=[.?!])\s+(?=[A-Z0-9])/).filter(Boolean);
const estimate = (say, wps) => say.split(/\s+/).length / wps + 0.35 * (sentences(say).length - 1);

function timeCut(name, chapters, pace) {
  let t = 0.6;
  const out = { cut: name, fps: FPS, chapters: [], cues: [] };
  let recorded = 0, total = 0;
  for (const [ci, ch] of chapters.entries()) {
    if (ci > 0) t += pace.chapterGap;
    out.chapters.push({ id: ch.id, title: ch.title, start: t });
    for (const cue of ch.cues) {
      total++;
      const wav = path.join(voiceDir, `${cue.id}.wav`);
      let voice = null, speech;
      if (fs.existsSync(wav)) {
        const info = wavInfo(wav);
        voice = { file: `voice/${cue.id}.wav`, trim: info.start };
        speech = info.end - info.start;
        recorded++;
      } else speech = estimate(cue.say, pace.wps);
      // Leave time to read what appears on screen, even for short lines.
      const visual = pace.visual * (1.4 + 1.1 * (cue.items?.length ?? 0));
      const dur = Math.max(speech + 0.5, visual);
      const parts = sentences(cue.say), chars = parts.reduce((a, s) => a + s.length, 0);
      let s0 = 0.25;
      const lines = parts.map((text) => { const d = (speech * text.length) / chars; const l = { text, start: s0, end: s0 + d }; s0 += d; return l; });
      out.cues.push({ id: cue.id, chapter: ci, start: t, dur, speech, voice, lines });
      t += dur + pace.gap;
    }
  }
  out.total = t + 0.8;
  out.recorded = `${recorded}/${total}`;
  return out;
}

const walk = timeCut("walkthrough", script.chapters, { wps: WORDS_PER_SECOND, gap: GAP, chapterGap: CHAPTER_GAP, visual: 1 });
const byId = Object.fromEntries(script.chapters.flatMap((c) => c.cues.map((q) => [q.id, q])));
const launchChapters = script.launch.map((ch) => ({ ...ch, cues: ch.cues.map((q) => ({ ...byId[q.from], ...q })) }));
const launch = timeCut("launch", launchChapters, { wps: 2.8, gap: 0.25, chapterGap: 0.35, visual: 0.8 });
fs.writeFileSync(path.join(outDir, "timings.json"), JSON.stringify({ walkthrough: walk, launch }, null, 1));

// ── Captions and chapter markers ──────────────────────────────────────────
const stamp = (s, sep) => {
  const ms = Math.round(s * 1000), h = Math.floor(ms / 3600000), m = Math.floor(ms / 60000) % 60, sec = Math.floor(ms / 1000) % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}${sep}${String(ms % 1000).padStart(3, "0")}`;
};
fs.mkdirSync(path.join(root, "captions"), { recursive: true });
for (const cut of [walk, launch]) {
  const cues = cut.cues.flatMap((c) => c.lines.map((l) => ({ text: l.text, start: c.start + l.start, end: c.start + l.end + 0.2 })));
  for (let i = 0; i + 1 < cues.length; i++) cues[i].end = Math.min(cues[i].end, cues[i + 1].start - 0.05);
  const name = cut.cut === "walkthrough" ? "twiggle-walkthrough" : "twiggle-launch";
  fs.writeFileSync(path.join(root, `captions/${name}.srt`), cues.map((c, i) => `${i + 1}\n${stamp(c.start, ",")} --> ${stamp(c.end, ",")}\n${c.text}\n`).join("\n"));
  fs.writeFileSync(path.join(root, `captions/${name}.vtt`), "WEBVTT\n\n" + cues.map((c) => `${stamp(c.start, ".")} --> ${stamp(c.end, ".")}\n${c.text}\n`).join("\n"));
  if (cut.cut === "walkthrough") {
    const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
    const lines = cut.chapters.map((c, i) => `${i === 0 ? "0:00" : mmss(c.start)} ${c.title}`);
    fs.writeFileSync(path.join(root, `captions/${name}-chapters.txt`), lines.join("\n") + "\n");
  }
}
for (const cut of [walk, launch]) console.log(`${cut.cut}: ${cut.total.toFixed(1)} s, voice recorded for ${cut.recorded} cues`);

// ── Recording script: one line per voice file, with the time it is given ──
const onScreen = (q) => q.items.map((i) => i.term ?? i.run ?? (i.mcp !== undefined ? `MCP call ${i.mcp}` : null) ?? i.screen ?? i.image ?? i.title ?? (i.say ? "your message to the agent" : null) ?? (i.code ? "code card" : null) ?? (i.ways ? "three cards" : null) ?? (i.tools ? "MCP tool list" : null)).filter(Boolean).join(", ");
const md = [
  "# Recording script",
  "",
  "Generated by `npm run data` from `voiceover/walkthrough.json`. Edit the JSON, not this file.",
  "",
  "## How to record",
  "",
  "1. Record each cue as its own file, named by its ID: `c06c.wav`, `L04.wav`. Read the text as written. Small rewordings are fine; the captions use the script text, so tell the editor (or edit the JSON) if you change words.",
  "2. WAV, mono or stereo, 44.1 or 48 kHz, 16 or 24 bit. Quiet room, same mic distance throughout. Leave a short pause at each end: the measuring step finds where speech starts and ends.",
  "3. Put the files in `launch-video/public/voice/` and run `npm run data`. Each cue is then timed to your take, captions and chapter markers are rewritten, and `npm run render` builds both videos with your voice.",
  "4. Missing files are fine: those cues fall back to an estimated length and stay silent, so you can record and check one chapter at a time.",
  "",
  "Target lengths are estimates at an unhurried pace. Going over is fine: the video stretches to fit.",
  "",
];
for (const [cutName, chapters, timing] of [["Walkthrough", script.chapters, walk], ["Launch cut (record separately)", launchChapters, launch]]) {
  md.push(`## ${cutName}`, "");
  const byCue = Object.fromEntries(timing.cues.map((q) => [q.id, q]));
  for (const ch of chapters) {
    md.push(`### ${ch.id} · ${ch.title}`, "", "| Cue | About | Say | On screen |", "| --- | --- | --- | --- |");
    for (const q of ch.cues) md.push(`| \`${q.id}\` | ${byCue[q.id].speech.toFixed(1)} s | ${q.say} | ${onScreen(q)} |`);
    md.push("");
  }
}
fs.writeFileSync(path.join(root, "docs/recording-script.md"), md.join("\n"));

// ── Plain list of every line to voice, for voiceover/say-macos.sh ─────────
const tsv = [...script.chapters.flatMap((c) => c.cues), ...launchChapters.flatMap((c) => c.cues)].map((q) => `${q.id}\t${q.say}`);
fs.writeFileSync(path.join(root, "voiceover/lines.tsv"), tsv.join("\n") + "\n");
