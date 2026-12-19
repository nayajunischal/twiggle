import { Easing, interpolate } from "remotion";

export const easeOut = Easing.bezier(0.16, 1, 0.3, 1);
export const easeInOut = Easing.bezier(0.65, 0, 0.35, 1);
export const soft = Easing.spring({ damping: 200 });

/** 0 → 1 between two frames, clamped. */
export function progress(frame: number, from: number, frames: number, easing = easeOut): number {
  return interpolate(frame, [from, from + Math.max(1, frames)], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing,
  });
}

/** Fade in at `from`, out at `to`; used for scene edges. */
export function fadeWindow(frame: number, from: number, to: number, fade = 10): number {
  return Math.min(progress(frame, from, fade), 1 - progress(frame, to - fade, fade, easeInOut));
}

/** Characters of `text` typed by `frame`, at `cps` characters a second. */
export function typed(text: string, frame: number, from: number, cps = 38, fps = 30): string {
  const n = Math.max(0, Math.floor(((frame - from) / fps) * cps));
  return text.slice(0, n);
}

export const typingEnd = (text: string, from: number, cps = 38, fps = 30) =>
  from + Math.ceil((text.length / cps) * fps);
