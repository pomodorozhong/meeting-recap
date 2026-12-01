#!/bin/bash
# Transcribe the Audio8 collection's fourteen scripted calls with Apple's on-device recognizer, with each call's
# declared locale and with zh-TW for every call, then score each run against the recognizer-candidate rule.
# No hand step. Plan and results: docs/experiments/2026-12-01-apple-speech-synthetic.md.
#
#   experiments/apple-speech/run.sh FIXTURES COLLECTION RUNS
#
# FIXTURES is the verified Audio8 collection (experiments/synthetic-call/collection.py). COLLECTION is the
# `collection` folder of the Audio8 reruns, for its saved Who segments and Turbo transcripts. RUNS gets
# apple-declared/ and apple-zh-tw/ (one <call>/asr.json each) and per run <run>-scores.json (score_transcripts.py)
# and <run>-rule.json (score_recognizer.py). Calls already transcribed are skipped. Run setup.sh once first.
set -eu
[[ $# -eq 3 ]] || { echo "usage: $0 FIXTURES COLLECTION RUNS" >&2; exit 2; }
root=$(cd "$(dirname "$0")/../.." && pwd)
here="$root/experiments/apple-speech"
synth="$root/experiments/synthetic-call"
[[ -d "$1" && -d "$2" ]] || { echo "no fixtures or collection folder" >&2; exit 2; }
fixtures=$(cd "$1" && pwd)
collection=$(cd "$2" && pwd)
mkdir -p "$3"
runs=$(cd "$3" && pwd)
case "$runs/" in "$root"/*) echo "RUNS must be outside the repository" >&2; exit 2;; esac
[[ -x "$root/experiments/pipelines/whisper-sortformer/.venv/bin/python" ]] || {
    echo "run uv sync --locked --project experiments/pipelines/whisper-sortformer first" >&2; exit 2; }
for locale in declared zh-TW; do
    run="apple-$(echo "$locale" | tr '[:upper:]' '[:lower:]')"
    echo "== Apple SpeechTranscriber, --locale $locale"
    python3 -I "$here/run.py" "$fixtures" "$runs/$run" --locale "$locale"
    uv run --locked --project "$synth" python "$synth/score_transcripts.py" "$fixtures" "$runs/$run" \
        --output "$runs/$run-scores.json"
    uv run --locked --project "$synth" python "$synth/score_recognizer.py" "$fixtures" "$collection" \
        "$runs/$run" "$runs/$run-scores.json" --output "$runs/$run-rule.json"
done
echo "Rule results are in $runs/apple-declared-rule.json and $runs/apple-zh-tw-rule.json. No hand step."
