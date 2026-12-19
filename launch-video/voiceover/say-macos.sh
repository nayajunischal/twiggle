#!/usr/bin/env bash
# Voice every line of the walkthrough and launch cut with macOS's built-in
# text-to-speech, one WAV per cue, into public/voice/. Run it on a Mac:
#
#   launch-video/voiceover/say-macos.sh                 # default voice
#   VOICE="Ava (Premium)" launch-video/voiceover/say-macos.sh
#   RATE=170 launch-video/voiceover/say-macos.sh        # words per minute
#
# List installed voices with: say -v '?'
# Better voices (marked Enhanced or Premium) are free downloads in System
# Settings > Accessibility > Spoken Content > System Voice > Manage Voices.
#
# Captions keep the script's exact text; only the spoken copy is respelled
# below so command flags and file names are read naturally.
set -euo pipefail
command -v say >/dev/null || { echo "This script needs macOS (the say command)." >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
out="$here/../public/voice"
mkdir -p "$out"
voice_args=()
[ -n "${VOICE:-}" ] && voice_args=(-v "$VOICE")
rate=${RATE:-175}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

spoken() {
  sed -E \
    -e 's/--([a-z])/dash dash \1/g' \
    -e 's/TWIGGLE_POSTGRES_URL/twiggle postgres U R L/g' \
    -e 's/TWIGGLE_REDIS_URL/twiggle redis U R L/g' \
    -e 's/\.env/dot env/g' \
    -e 's/twiggle mcp/twiggle M C P/g' \
    -e 's/README/read me/g' \
    -e 's/Git 2\.35/Git 2 point 35/g' \
    -e 's/Python 3\.9/Python 3 point 9/g' \
    -e 's/twiggle_([a-z]+)/twiggle \1/g'
}

count=0
while IFS=$'\t' read -r id text; do
  [ -n "$id" ] || continue
  printf '%s\n' "$text" | spoken > "$tmp/line.txt"
  say "${voice_args[@]}" -r "$rate" -f "$tmp/line.txt" -o "$tmp/$id.aiff"
  afconvert -f WAVE -d LEI16@48000 -c 1 "$tmp/$id.aiff" "$out/$id.wav"
  count=$((count + 1))
  printf '\r%d voiced (%s)' "$count" "$id"
done < "$here/lines.tsv"
echo
echo "Wrote $count files to public/voice/."
echo "Next: commit and push them, or run: npm run data && npm run render"
