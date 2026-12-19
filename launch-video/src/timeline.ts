import pacing from "./pacing.json";
import timings from "./timings.json";

// The narration sets the clock. Each cut lists its cues in order with the
// silence before each one, so the video breathes where results need reading.
export const FPS = 30;

type Sentence = { text: string; start: number; end: number };
type Cue = { id: string; duration: number; sentences: Sentence[] };
type CutName = keyof typeof timings;

export type TimedCue = {
  id: string;
  from: number; // frame the cue's audio starts
  frames: number; // frames of audio
  sentences: { text: string; from: number; to: number }[];
};

export type Timeline = { cues: Record<string, TimedCue>; list: TimedCue[]; total: number };

const sec = (s: number) => Math.round(s * FPS);

export function buildTimeline(cut: CutName, before: Record<string, number>, tail: number): Timeline {
  let at = 0;
  const list: TimedCue[] = [];
  for (const cue of timings[cut] as Cue[]) {
    at += before[cue.id] ?? 0.4;
    const from = sec(at);
    list.push({
      id: cue.id,
      from,
      frames: sec(cue.duration),
      sentences: cue.sentences.map((s) => ({ text: s.text, from: from + sec(s.start), to: from + sec(s.end) })),
    });
    at += cue.duration;
  }
  return { cues: Object.fromEntries(list.map((c) => [c.id, c])), list, total: sec(at + tail) };
}

/** Frame at a fraction through one sentence: a cheap word-level sync. */
export function within(cue: TimedCue, sentence: number, fraction: number): number {
  const s = cue.sentences[sentence];
  return Math.round(s.from + (s.to - s.from) * fraction);
}

export const main = buildTimeline("main", pacing.main.before, pacing.main.tail);
export const vertical = buildTimeline("vertical", pacing.vertical.before, pacing.vertical.tail);
export const teaser = buildTimeline("teaser", pacing.teaser.before, pacing.teaser.tail);
