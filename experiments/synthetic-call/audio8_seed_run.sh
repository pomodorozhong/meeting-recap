#!/bin/bash
# Find out whether Audio8-TTS's own voice changes with the seed and gate every seed's voice; check the comma before
# timeout in handoff turn 10; then voice the collection scripts with Audio8 copying Qwen's vivian or serena in place
# of the F5 voice, and gate every voice. Plan and results: docs/experiments/2026-11-29-audio8-seed-voices.md.
#
#   experiments/synthetic-call/audio8_seed_run.sh OUT COLLECTION [COPIES]
#
# COLLECTION is the verified 17-recording collection (collection.py), and COPIES, if given, is the seed-7 folder of
# audio8_voice_run.sh (#95's copied voices); both are only read. OUT gets:
#   seed-references/   each seed's two clips spoken with no reference
#   seed-NN/           per seed: sentences/ (the two clips as a call) and handoff/ voiced in that seed's voice,
#                      with handoff/voice-check.json from the gate and voice-turns.json
#   seed-summary.json  per seed: pitch, gate verdict, English terms heard
#   comma-check/       handoff turn 10 with and without a space after its comma, with comma-check.json
#   vivian/            all fourteen calls, Simplified text with that space and the particle 著 written 着, seed 7,
#                      F5's speakers copied from vivian
#   serena/            the six calls with an F5 speaker, the same way with serena
#   vivian-phone/, serena-phone/  those six calls with only the F5 speaker's lines voiced again, copying vivian or
#                      serena reading a longer sample (reference/audio8-samples.json); other lines reused from vivian/
#   voice-turns-current.json  the current collection scored turn by turn
# each with handoff/voice-check.json and voice-turns.json, and a comparison page in OUT/compare
# with only the F5 speaker's turns, the only ones that differ between the versions, each marked where Whisper
# made Mandarin errors, and OUT/compare/per-script.json with each version's errors per call and the lowest among
# the versions that passed the gate, which the script also prints.
# Seeds, calls and reports already done are skipped.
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
for folder in "$out"/seed-[0-9][0-9]; do
    [[ -e "$folder/handoff/voice-check.json" ]] || gate "$folder/handoff"
    turns "$folder"
done
run "$here/audition_audio8_seeds.py" "$out" --seeds "$seeds" --summary
[[ -e "$out/comma-check/comma-check.json" ]] || run "$here/audio8_comma_check.py" "$out/comma-check" "$out/seed-references"
echo "== The collection, with vivian, then serena, in place of the F5 voice"
run "$here/generate_audio8.py" "$out/vivian" --simplified --space-latin --zhe --copy f5-news-female=vivian
run "$here/generate_audio8.py" "$out/serena" script handoff logistics scheduling design onboarding \
    --simplified --space-latin --zhe --copy f5-news-female=serena
echo "== The F5 speaker's lines again, copying vivian and serena speaking a longer sample"
for name in vivian serena; do
    run "$here/generate_audio8.py" "$out/$name-phone" script handoff logistics scheduling design onboarding \
        --simplified --space-latin --zhe --copy f5-news-female=$name --sample f5-news-female=phone-call \
        --only-voice f5-news-female --reuse "$out/vivian"
done
for name in vivian serena vivian-phone serena-phone; do
    gate "$out/$name/handoff"
    turns "$out/$name"
done
if [[ -e "$out/voice-turns-current.json" ]]; then echo "$out/voice-turns-current.json: already written, skipping"
else run "$here/check_voice_turns.py" "$collection" --output "$out/voice-turns-current.json"; fi
run "$here/compare_voices.py" "$out/compare" current="$collection" ${copies[@]+"${copies[@]}"} \
    vivian="$out/vivian" serena="$out/serena" vivian-phone="$out/vivian-phone" serena-phone="$out/serena-phone" --only-voice f5-news-female \
    --turns current="$out/voice-turns-current.json" --per-script
echo "Hand step left: break the ties above by ear on the comparison page, and pin the picks in"
echo "  $here/reference/audio8-voice-picks.json"
echo "The page:"
echo "  python3 -m http.server 5207 --bind 127.0.0.1 --directory $out/compare"
