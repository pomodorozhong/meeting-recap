#!/bin/bash
# Transcribe the collection's fourteen scripted calls with LFM3-Audio-2B in both prompt configurations, then score
# each run. No hand step. Plan and results: docs/experiments/2026-11-27-lfm3-asr-synthetic.md.
#
#   experiments/lfm3-audio/run.sh FIXTURES RUNS
#
# FIXTURES is the verified 17-recording collection (experiments/synthetic-call/collection.py). RUNS gets
# lfm3-declared/ and lfm3-auto/ (one <call>/asr.json each, from run.py) and lfm3-declared-scores.json and
# lfm3-auto-scores.json (from score_transcripts.py). Calls already transcribed are skipped.
set -eu
[[ $# -eq 2 ]] || { echo "usage: $0 FIXTURES RUNS" >&2; exit 2; }
root=$(cd "$(dirname "$0")/../.." && pwd)
here="$root/experiments/lfm3-audio"
synth="$root/experiments/synthetic-call"
[[ -d "$1" ]] || { echo "no fixtures folder: $1" >&2; exit 2; }
fixtures=$(cd "$1" && pwd)
mkdir -p "$2"
runs=$(cd "$2" && pwd)
for prompt in declared auto; do
    echo "== LFM3, --prompt $prompt"
    uv run --frozen --project "$here" python "$here/run.py" "$fixtures" "$runs/lfm3-$prompt" --prompt "$prompt"
done
for prompt in declared auto; do
    uv run --locked --project "$synth" python "$synth/score_transcripts.py" "$fixtures" "$runs/lfm3-$prompt" \
        --output "$runs/lfm3-$prompt-scores.json"
done
echo "Scores are in $runs/lfm3-declared-scores.json and $runs/lfm3-auto-scores.json. No hand step."
