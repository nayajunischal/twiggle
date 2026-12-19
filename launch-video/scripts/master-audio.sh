#!/usr/bin/env bash
# Normalize each rendered video's audio to -16 LUFS with a -1.5 dBTP ceiling
# (two-pass EBU R128 loudnorm). The video stream is copied unchanged.
# Files without audio, or with only silence (no voice recorded yet), are skipped.
set -euo pipefail
cd "$(dirname "$0")/../out"
for f in twiggle-walkthrough-1920x1080.mp4 twiggle-launch-1920x1080.mp4; do
  [ -f "$f" ] || continue
  peak=$(ffmpeg -hide_banner -nostats -i "$f" -af volumedetect -f null - 2>&1 | sed -n 's/.*max_volume: \(-*[0-9.inf]*\) dB/\1/p')
  case "$peak" in ''|-inf|-9[0-9]*) echo "skipped $f (no audible audio)"; continue;; esac
  stats=$(ffmpeg -hide_banner -nostats -i "$f" -af loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json -f null - 2>&1 |
    sed -n '/^{/,/^}/p')
  get() { echo "$stats" | python3 -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }
  filter="loudnorm=I=-16:TP=-1.5:LRA=11:measured_I=$(get input_i):measured_TP=$(get input_tp)"
  filter="$filter:measured_LRA=$(get input_lra):measured_thresh=$(get input_thresh):offset=$(get target_offset):linear=true"
  ffmpeg -hide_banner -loglevel error -y -i "$f" -c:v copy -af "$filter" -ar 48000 -c:a aac -b:a 192k "${f%.mp4}.mastered.mp4"
  mv "${f%.mp4}.mastered.mp4" "$f"
  echo "mastered $f"
done
