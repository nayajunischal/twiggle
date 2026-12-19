// Times the film from its narration and writes src/film/timing.json plus
// captions (SRT and WebVTT). Run after voiceover/synth.py.
import fs from "node:fs";

const LEAD = 0.45; // picture before the voice starts in each beat
const TAIL = 0.85; // breath after it
const script = JSON.parse(fs.readFileSync("voiceover/film.json", "utf8"));
const voice = JSON.parse(fs.readFileSync("src/film/voice.json", "utf8"));

let at = 0;
const beats = script.beats.map((b) => {
  const v = voice[b.id];
  const dur = Math.max(b.min, LEAD + v.speech + TAIL);
  const beat = { id: b.id, start: +at.toFixed(3), dur: +dur.toFixed(3), speech: v.speech, lead: LEAD, sentences: v.sentences };
  at += dur;
  return beat;
});
const total = +at.toFixed(3);
fs.writeFileSync("src/film/timing.json", JSON.stringify({ total, beats }, null, 1) + "\n");

const stamp = (s, sep) => {
  const ms = Math.round(s * 1000);
  const p = (n, w = 2) => String(n).padStart(w, "0");
  return `${p(Math.floor(ms / 3600000))}:${p(Math.floor(ms / 60000) % 60)}:${p(Math.floor(ms / 1000) % 60)}${sep}${p(ms % 1000, 3)}`;
};
const cues = beats.flatMap((b) => b.sentences.map((s) => [b.start + LEAD + s.start, b.start + LEAD + s.end + 0.3, s.text]));
fs.mkdirSync("captions", { recursive: true });
fs.writeFileSync("captions/twiggle-film.srt", cues.map(([a, z, x], i) => `${i + 1}\n${stamp(a, ",")} --> ${stamp(z, ",")}\n${x}\n`).join("\n"));
fs.writeFileSync("captions/twiggle-film.vtt", "WEBVTT\n\n" + cues.map(([a, z, x]) => `${stamp(a, ".")} --> ${stamp(z, ".")}\n${x}\n`).join("\n"));
console.log(`film: ${total.toFixed(1)} s, ${beats.length} beats, ${cues.length} captions`);
