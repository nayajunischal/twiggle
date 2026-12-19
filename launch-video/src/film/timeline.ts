// Scene timing, from scripts/film-data.mjs (each beat lasts as long as its
// narration plus a lead-in and a breath, or its minimum).
import timing from "./timing.json";

export const FPS = 48;
type Sentence = { text: string; start: number; end: number };
type Raw = { total: number; beats: { id: string; start: number; dur: number; speech: number; lead: number; sentences: Sentence[] }[] };
const raw = timing as Raw;

export type Beat = { id: string; start: number; dur: number; speech: number; s: number[]; e: number[]; sentences: Sentence[] };
// s and e: each sentence's start and end in the beat's own time.
export const beats: Beat[] = raw.beats.map((b) => ({ ...b, s: b.sentences.map((x) => b.lead + x.start), e: b.sentences.map((x) => b.lead + x.end) }));
export const TOTAL = raw.total;
export const LEAD = raw.beats[0].lead;
