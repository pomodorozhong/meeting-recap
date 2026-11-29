#!/bin/bash
# Voice the collection scripts with Audio8-TTS, run the English-word gate on every version of handoff, and score
# Audio8, the collection and LFM3 turn by turn. Plan and results: docs/experiments/2026-11-28-audio8-tts-synthetic.md.
#
#   experiments/synthetic-call/audio8_voice_run.sh OUT COLLECTION LFM3
#
# COLLECTION is the verified 17-recording collection (collection.py) and LFM3 is the folder lfm3_voice_run.sh
# wrote; both are only read. OUT gets one folder per version, each in the collection's layout with
# audio8-report.json per call, references/, and handoff/voice-check.json from the gate:
#   script-text/  handoff from the script's Traditional text, seed 7
#   seed-7/       all fourteen calls from Simplified text, seed 7, with voice-turns.json
#   seed-8/, seed-9/  handoff from Simplified text, seeds 8 and 9, each with voice-turns.json
# and voice-turns-collection.json and voice-turns-lfm3.json for the other two voices. Calls already voiced and
# turn reports already written are skipped.
set -eu
[[ $# -eq 3 ]] || { echo "usage: $0 OUT COLLECTION LFM3" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
for input in "$2" "$3"; do
    [[ -f "$input/handoff/manifest.json" ]] || { echo "$input holds no generated handoff call" >&2; exit 2; }
done
collection=$(cd "$2" && pwd)
lfm3=$(cd "$3" && pwd)
mkdir -p "$1"
out=$(cd "$1" && pwd)
run() { uv run --locked --project "$here" python "$@"; }
# The gate exits 1 both when the voice fails, which is a result, and when it can't run; only a report tells them apart.
gate() {
    rm -f "$1/voice-check.json"
    run "$here/check_voice.py" "$1" && return 0
    [[ -e "$1/voice-check.json" ]] || { echo "the gate did not run on $1" >&2; exit 1; }
}
turns() {  # FOLDER REPORT
    if [[ -e "$2" ]]; then echo "$2: already written, skipping"; else run "$here/check_voice_turns.py" "$1" --output "$2"; fi
}
echo "== Audio8, script text, seed 7"
run "$here/generate_audio8.py" "$out/script-text" handoff
gate "$out/script-text/handoff"
echo "== Audio8, Simplified, seed 7, all fourteen calls"
run "$here/generate_audio8.py" "$out/seed-7" --simplified
gate "$out/seed-7/handoff"
for seed in 8 9; do
    echo "== Audio8, Simplified, seed $seed"
    run "$here/generate_audio8.py" "$out/seed-$seed" handoff --simplified --seed "$seed"
    gate "$out/seed-$seed/handoff"
done
echo "== Turn by turn"
for seed in 7 8 9; do turns "$out/seed-$seed" "$out/seed-$seed/voice-turns.json"; done
turns "$collection" "$out/voice-turns-collection.json"
turns "$lfm3" "$out/voice-turns-lfm3.json"
echo "Hand step left: listen, for example on the comparison page:"
echo "  uv run --locked --project $here python $here/compare_voices.py $out/compare current=$collection audio8=$out/seed-7 lfm3=$lfm3"
