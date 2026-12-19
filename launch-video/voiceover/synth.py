"""Synthesize the film's narration with Kokoro (Apache-2.0, runs locally).

    python voiceover/synth.py MODEL.onnx VOICES.bin

Reads voiceover/film.json, writes one WAV per beat to public/film/voice/ and
src/film/voice.json with each beat's speech length and each sentence's start
and end, which the film uses for scene timing and captions. Model files:
https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0
"""

import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "public" / "film" / "voice"
PAUSE = {"?": 0.34, ".": 0.32, ",": 0.2}  # seconds of silence after a sentence


def trim(samples, rate, floor=0.012, pad=0.04):
    loud = np.flatnonzero(np.abs(samples) > floor)
    if not loud.size:
        return samples
    edge = int(pad * rate)
    return samples[max(loud[0] - edge, 0):loud[-1] + edge]


def main():
    model, voices = sys.argv[1:3]
    script = json.loads((ROOT / "voiceover" / "film.json").read_text())
    kokoro = Kokoro(model, voices)
    OUT.mkdir(parents=True, exist_ok=True)
    beats = {}
    for beat in script["beats"]:
        parts, sentences, at, rate = [], [], 0.0, 24000
        for sentence in beat["sentences"]:
            say = sentence["say"] if isinstance(sentence, dict) else sentence
            show = sentence["show"] if isinstance(sentence, dict) else sentence
            samples, rate = kokoro.create(say, voice=script["voice"], speed=script["speed"], lang="en-us")
            samples = trim(samples, rate)
            length = len(samples) / rate
            sentences.append({"text": show, "start": round(at, 3), "end": round(at + length, 3)})
            gap = PAUSE.get(say[-1], 0.25)
            parts += [samples, np.zeros(int(gap * rate), dtype=samples.dtype)]
            at += length + gap
        audio = np.concatenate(parts[:-1])
        sf.write(OUT / f"{beat['id']}.wav", audio, rate)
        beats[beat["id"]] = {"speech": round(len(audio) / rate, 3), "sentences": sentences}
        print(beat["id"], f"{len(audio) / rate:.2f}s")
    (ROOT / "src" / "film" / "voice.json").write_text(json.dumps(beats, indent=1) + "\n")


if __name__ == "__main__":
    main()
