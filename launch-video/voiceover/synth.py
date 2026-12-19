"""Synthesize the narration with Kokoro (Apache-2.0) and write its timings.

    python synth.py MODEL.onnx VOICES.bin

Reads script.json, writes one WAV per cue to ../public/audio/<cut>/<id>.wav and
../src/timings.json with each cue's length and each sentence's start and end
inside it, which the video uses for timing and captions. Model files:
https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0
"""

import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

HERE = Path(__file__).resolve().parent
AUDIO = HERE.parent / "public" / "audio"
PAUSE = {"?": 0.32, ".": 0.30, ",": 0.2}  # seconds of silence after a sentence


def trim(samples, rate, floor=0.012, pad=0.04):
    loud = np.flatnonzero(np.abs(samples) > floor)
    if not loud.size:
        return samples
    edge = int(pad * rate)
    return samples[max(loud[0] - edge, 0):loud[-1] + edge]


def main():
    model, voices = sys.argv[1:3]
    script = json.loads((HERE / "script.json").read_text())
    kokoro = Kokoro(model, voices)
    timings = {}
    for cut, cues in script["cuts"].items():
        (AUDIO / cut).mkdir(parents=True, exist_ok=True)
        timings[cut] = []
        for cue in cues:
            parts, sentences, at, rate = [], [], 0.0, 24000
            for sentence in cue["sentences"]:
                say = sentence["say"] if isinstance(sentence, dict) else sentence
                show = sentence["show"] if isinstance(sentence, dict) else sentence
                samples, rate = kokoro.create(say, voice=script["voice"], speed=script["speed"], lang="en-us")
                samples = trim(samples, rate)
                length = len(samples) / rate
                sentences.append({"text": show, "start": round(at, 3), "end": round(at + length, 3)})
                gap = PAUSE.get(say[-1], 0.25)
                parts += [samples, np.zeros(int(gap * rate), dtype=samples.dtype)]
                at += length + gap
            audio = np.concatenate(parts[:-1])  # no trailing pause
            sf.write(AUDIO / cut / f"{cue['id']}.wav", audio, rate)
            timings[cut].append({"id": cue["id"], "duration": round(len(audio) / rate, 3), "sentences": sentences})
            print(cut, cue["id"], f"{len(audio) / rate:.2f}s")
        total = sum(c["duration"] for c in timings[cut])
        print(f"{cut}: {total:.1f}s of speech")
    (HERE.parent / "src" / "timings.json").write_text(json.dumps(timings, indent=1) + "\n")


if __name__ == "__main__":
    main()
