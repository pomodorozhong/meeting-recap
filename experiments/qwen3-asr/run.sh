#!/bin/bash
# Transcribe the Audio8 collection's fourteen scripted calls with Qwen3-ASR, with the language declared and without,
# then score each run against the recognizer-candidate rule. No hand step.
# Plan and results: docs/experiments/2026-12-01-qwen3-asr-synthetic.md.
#
#   experiments/qwen3-asr/run.sh FIXTURES COLLECTION RUNS
#
# FIXTURES is the verified Audio8 collection (experiments/synthetic-call/collection.py). COLLECTION is the
# `collection` folder of the Audio8 reruns, for its saved Who segments and Turbo transcripts. RUNS gets
# qwen3-declared/ and qwen3-auto/ (one <call>/asr.json each), each run's /usr/bin/time report, and per run
# <run>-scores.json (score_transcripts.py) and <run>-rule.json (score_recognizer.py). Calls already transcribed
# are skipped. Run setup.sh once first.
set -eu
[[ $# -eq 3 ]] || { echo "usage: $0 FIXTURES COLLECTION RUNS" >&2; exit 2; }
root=$(cd "$(dirname "$0")/../.." && pwd)
here="$root/experiments/qwen3-asr"
synth="$root/experiments/synthetic-call"
[[ -d "$1" && -d "$2" ]] || { echo "no fixtures or collection folder" >&2; exit 2; }
fixtures=$(cd "$1" && pwd)
collection=$(cd "$2" && pwd)
mkdir -p "$3"
runs=$(cd "$3" && pwd)
case "$runs/" in "$root"/*) echo "RUNS must be outside the repository" >&2; exit 2;; esac
[[ -x "$root/experiments/pipelines/whisper-sortformer/.venv/bin/python" ]] || {
    echo "run uv sync --locked --project experiments/pipelines/whisper-sortformer first" >&2; exit 2; }
for language in declared auto; do
    echo "== Qwen3-ASR, --language $language"
    /usr/bin/time -l -o "$runs/qwen3-$language.time" \
        uv run --locked --project "$here" python "$here/run.py" "$fixtures" "$runs/qwen3-$language" --language "$language"
done
for language in declared auto; do
    uv run --locked --project "$synth" python "$synth/score_transcripts.py" "$fixtures" "$runs/qwen3-$language" \
        --output "$runs/qwen3-$language-scores.json"
    uv run --locked --project "$synth" python "$synth/score_recognizer.py" "$fixtures" "$collection" \
        "$runs/qwen3-$language" "$runs/qwen3-$language-scores.json" --output "$runs/qwen3-$language-rule.json"
done
echo "Rule results are in $runs/qwen3-declared-rule.json and $runs/qwen3-auto-rule.json. No hand step."
