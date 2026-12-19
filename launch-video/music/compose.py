"""Compose the launch cut's original music bed.

    python compose.py

Everything here is synthesized from sine waves and noise, so the audio is
original to this project with no third-party samples. Writes to
../public/audio/: music.wav (62 s, 90 BPM, D major, quiet problem section
that opens up around 12 s).
"""

import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, filtfilt

RATE = 44100
BPM = 90
BEAT = 60 / BPM
BAR = 4 * BEAT
LENGTH = 62.0
OUT = Path(__file__).resolve().parent.parent / "public" / "audio"
rng = np.random.default_rng(7)


def hz(note):
    return 440.0 * 2 ** ((note - 69) / 12)


def lowpass(x, cutoff):
    """Zero-phase second-order low-pass."""
    b, a = butter(2, cutoff / (RATE / 2))
    return filtfilt(b, a, x)


def envelope(n, attack, release):
    env = np.ones(n)
    a, r = int(attack * RATE), int(release * RATE)
    env[:a] = np.linspace(0, 1, a)
    env[-r:] *= np.linspace(1, 0, r)
    return env


def pad_voice(note, seconds):
    t = np.arange(int(seconds * RATE)) / RATE
    f = hz(note)
    wave = sum(np.sin(2 * np.pi * f * (1 + d) * t + p) for d, p in ((-0.003, 0), (0.003, 1.3), (0, 2.1)))
    wave += 0.25 * np.sin(2 * np.pi * 2 * f * t)
    return wave * envelope(len(t), 1.2, 1.6) / 3.5


def pluck(note, seconds=1.4):
    t = np.arange(int(seconds * RATE)) / RATE
    f = hz(note)
    mod = 0.6 * np.exp(-t * 9) * np.sin(2 * np.pi * 2 * f * t)
    return np.sin(2 * np.pi * f * t + mod) * np.exp(-t * 3.2) * envelope(len(t), 0.004, 0.05)


def add(track, start, sound, gain, pan=0.0):
    i = int(start * RATE)
    end = min(i + len(sound), len(track))
    if end > i:
        track[i:end, 0] += sound[:end - i] * gain * (1 - pan) / 2 * 2 ** 0.5
        track[i:end, 1] += sound[:end - i] * gain * (1 + pan) / 2 * 2 ** 0.5


# D major: Dmaj9, Bm11, Gmaj7, A6sus — one chord per bar.
CHORDS = [
    (38, [62, 66, 69, 73, 76]),
    (35, [59, 62, 66, 69, 76]),
    (43, [59, 62, 66, 71, 74]),
    (45, [57, 62, 64, 66, 69]),
]
LIFT = 12.0  # seconds: the product appears; the arrangement opens up


def compose(length=LENGTH, lift=LIFT):
    track = np.zeros((int(length * RATE), 2))
    bars = int(length // BAR) + 1
    for b in range(bars):
        start = b * BAR
        bass, notes = CHORDS[b % 4]
        lifted = start >= lift
        for k, n in enumerate(notes):
            add(track, start, pad_voice(n, BAR + 1.5), 0.10 if lifted else 0.075, pan=(k - 2) * 0.25)
        if lifted:
            add(track, start, pad_voice(bass, BAR + 0.5), 0.10)
            # A gentle eighth-note arpeggio, two octaves of the chord.
            pattern = [notes[0], notes[2], notes[4], notes[2] + 12, notes[1] + 12, notes[4], notes[3], notes[2]]
            for s, n in enumerate(pattern):
                add(track, start + s * BEAT / 2, pluck(n), 0.05 if s % 2 else 0.07, pan=0.35 if s % 2 else -0.35)
            # Soft shaker on the off-beats.
            for s in range(8):
                hit = rng.standard_normal(int(0.05 * RATE)) * np.exp(-np.arange(int(0.05 * RATE)) / RATE * 90)
                add(track, start + s * BEAT / 2 + BEAT / 4, np.diff(hit, prepend=0), 0.012 if s % 2 else 0.02)
        else:
            # Problem section: one sparse, low pluck per bar.
            add(track, start + BEAT * 2, pluck(notes[0] - 12, 2.5), 0.06)
    left, right = (lowpass(track[:, c], 5200) for c in (0, 1))
    track = np.stack([left, right], axis=1)
    fade = int(3.0 * RATE)
    track[-fade:] *= np.linspace(1, 0, fade)[:, None]
    track[:int(0.8 * RATE)] *= np.linspace(0, 1, int(0.8 * RATE))[:, None]
    return track / np.max(np.abs(track)) * 0.7


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    sf.write(OUT / "music.wav", compose(), RATE)
    # The demo's bed is as long as the walkthrough and opens up when Twiggle
    # enters the story (the "A tip from a friend" chapter).
    timing = json.loads((OUT.parent.parent / "src" / "walkthrough" / "timings.json").read_text())["walkthrough"]
    tip = next(ch["start"] for ch in timing["chapters"] if ch["title"] == "A tip from a friend")
    # Compressed with FFmpeg: a five-minute WAV is too large to keep in Git.
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "demo.wav"
        sf.write(wav, compose(timing["total"] + 1, tip), RATE)
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(wav), "-c:a", "libvorbis", "-q:a", "5",
                        str(OUT / "music-demo.ogg")], check=True)
    print("wrote", sorted(p.name for p in OUT.glob("*.wav")))
