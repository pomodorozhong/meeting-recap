#!/bin/bash
# Find out whether Audio8-TTS's own voice changes with the seed, gate every seed's voice on the English-word gate,
# and, once a seed is chosen per voice, voice the collection scripts with those voices and gate every voice.
# Plan and results: docs/experiments/2026-11-29-audio8-seed-voices.md.
#
#   experiments/synthetic-call/audio8_seed_run.sh OUT COLLECTION [COPIES]
#
# COLLECTION is the verified 17-recording collection (collection.py), and COPIES, if given, is the seed-7 folder of
# audio8_voice_run.sh (#95's copied voices); both are only read. OUT gets:
#   seed-references/   each seed's two clips spoken with no reference, the clips a chosen voice is copied from
#   seed-NN/           per seed: sentences/ (the two clips as a call) and handoff/ voiced in that seed's voice,
#                      with handoff/voice-check.json from the gate and voice-turns.json
#   seed-summary.json  per seed: pitch, gate verdict, English terms heard
# Then, only once reference/audio8-seed-voices.json names a seed per voice (the hand step):
#   collection/        all fourteen calls, Simplified text, seed 7, with handoff/voice-check.json and voice-turns.json
# and a comparison page in OUT/compare. Seeds and calls already done are skipped.
set -eu
[[ $# -eq 2 || $# -eq 3 ]] || { echo "usage: $0 OUT COLLECTION [COPIES]" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
seeds=${SEEDS:-1-16}
[[ -f "$2/handoff/manifest.json" ]] || { echo "$2 holds no generated handoff call" >&2; exit 2; }
collection=$(cd "$2" && pwd)
copies=()
if [[ $# -eq 3 ]]; then
    [[ -f "$3/handoff/manifest.json" ]] || { echo "$3 holds no generated handoff call" >&2; exit 2; }
    copies=("copies=$(cd "$3" && pwd)")
fi
mkdir -p "$1"
out=$(cd "$1" && pwd)
run() { uv run --locked --project "$here" python "$@"; }
# The gate exits 1 both when the voice fails, which is a result, and when it can't run; only a report tells them apart.
gate() {
    rm -f "$1/voice-check.json"
    run "$here/check_voice.py" "$1" && return 0
    [[ -e "$1/voice-check.json" ]] || { echo "the gate did not run on $1" >&2; exit 1; }
}
turns() {  # FOLDER
    if [[ -e "$1/voice-turns.json" ]]; then echo "$1/voice-turns.json: already written, skipping"
    else run "$here/check_voice_turns.py" "$1" --output "$1/voice-turns.json"; fi
}
echo "== Audio8's own voice on seeds $seeds"
run "$here/audition_audio8_seeds.py" "$out" --seeds "$seeds"
versions=()
for folder in "$out"/seed-[0-9][0-9]; do
    [[ -e "$folder/handoff/voice-check.json" ]] || gate "$folder/handoff"
    turns "$folder"
    versions+=("$(basename "$folder")=$folder")
done
run "$here/audition_audio8_seeds.py" "$out" --seeds "$seeds" --summary
voices="$here/reference/audio8-seed-voices.json"
if [[ ! -f "$voices" ]]; then
    run "$here/compare_voices.py" "$out/compare" current="$collection" ${copies[@]+"${copies[@]}"} "${versions[@]}"
    echo "Hand step left: listen on the comparison page, pick a seed per voice and pin it in $voices:"
    echo "  python3 -m http.server 5207 --bind 127.0.0.1 --directory $out/compare"
    exit 0
fi
echo "== The collection in the chosen seed voices"
run "$here/generate_audio8.py" "$out/collection" --simplified --voices "$voices"
gate "$out/collection/handoff"
turns "$out/collection"
run "$here/compare_voices.py" "$out/compare" current="$collection" ${copies[@]+"${copies[@]}"} seeds="$out/collection"
echo "Hand step left: listen on the comparison page:"
echo "  python3 -m http.server 5207 --bind 127.0.0.1 --directory $out/compare"
