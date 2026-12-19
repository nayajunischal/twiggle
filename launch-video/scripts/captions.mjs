// Write SRT and WebVTT captions for each narrated cut, one cue per sentence,
// timed exactly as the video places the narration (src/timings.json plus the
// pauses in src/pacing.json, rounded to frames the same way).
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";

const read = (p) => JSON.parse(readFileSync(new URL(p, import.meta.url), "utf8"));
const timings = read("../src/timings.json");
const pacing = read("../src/pacing.json");
const FPS = 30;
const files = { main: "twiggle-launch-1920x1080", vertical: "twiggle-vertical-1080x1920", teaser: "twiggle-teaser-15s" };

const stamp = (seconds, sep) => {
  const ms = Math.round(seconds * 1000);
  const h = String(Math.floor(ms / 3600000)).padStart(2, "0");
  const m = String(Math.floor(ms / 60000) % 60).padStart(2, "0");
  const s = String(Math.floor(ms / 1000) % 60).padStart(2, "0");
  return `${h}:${m}:${s}${sep}${String(ms % 1000).padStart(3, "0")}`;
};

mkdirSync(new URL("../captions/", import.meta.url), { recursive: true });
for (const [cut, name] of Object.entries(files)) {
  const cues = [];
  let at = 0;
  for (const cue of timings[cut]) {
    at += pacing[cut].before[cue.id];
    const from = Math.round(at * FPS);
    for (const s of cue.sentences) {
      cues.push({ text: s.text, start: (from + Math.round(s.start * FPS)) / FPS, end: (from + Math.round(s.end * FPS) + 6) / FPS });
    }
    at += cue.duration;
  }
  // Keep each caption until the next one starts if they would overlap.
  cues.forEach((c, i) => { if (cues[i + 1] && c.end > cues[i + 1].start) c.end = cues[i + 1].start; });
  const srt = cues.map((c, i) => `${i + 1}\n${stamp(c.start, ",")} --> ${stamp(c.end, ",")}\n${c.text}\n`).join("\n");
  const vtt = "WEBVTT\n\n" + cues.map((c) => `${stamp(c.start, ".")} --> ${stamp(c.end, ".")}\n${c.text}\n`).join("\n");
  writeFileSync(new URL(`../captions/${name}.srt`, import.meta.url), srt);
  writeFileSync(new URL(`../captions/${name}.vtt`, import.meta.url), vtt);
  console.log(`captions/${name}.srt and .vtt: ${cues.length} captions`);
}
