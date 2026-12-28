#!/bin/bash
# Transcribe the Audio8 collection's fourteen scripted calls with Qwen3-ASR, with the language declared and without,
# then score each run against the recognizer-candidate rule. No hand step.
# Plan and results: docs/experiments/2026-12-01-qwen3-asr-synthetic.md (1.7B) and
# docs/experiments/2026-12-04-qwen3-asr-0.6b-synthetic.md (0.6B) and
# docs/experiments/2026-12-28-qwen3-asr-0.6b-zh-tw-q8.md (0.6B zh-TW, 8-bit).
#
#   experiments/qwen3-asr/run.sh FIXTURES COLLECTION RUNS [--model 1.7b|0.6b|0.6b-zh-tw-q8 [RECORDING ...]]
#
# FIXTURES is the verified Audio8 collection (experiments/synthetic-call/collection.py). COLLECTION is the
# `collection` folder of the Audio8 reruns, for its saved Who segments and Turbo transcripts. RUNS gets
# qwen3-declared/ and qwen3-auto/ for the 1.7B model, or qwen3-0.6b-declared/ and qwen3-0.6b-auto/ for the 0.6B
# (one <call>/asr.json each), each run's /usr/bin/time report, and per run
# <run>-scores.json (score_transcripts.py) and <run>-rule.json (score_recognizer.py). Calls already transcribed
# are skipped. Each RECORDING (any format ffmpeg reads) is then transcribed by memory.py in a process of its own, for its
# time and peak memory, into <prefix>-recordings/<number>/, numbered in the order given. Those folders hold transcripts,
# so keep RUNS private when a recording is. With LOW_MEMORY=1 in the environment, memory.py loads the aligner first with
# a smaller MLX cache, and the folder is <prefix>-recordings-low-memory/. Run setup.sh once first.
set -eu
usage="usage: $0 FIXTURES COLLECTION RUNS [--model 1.7b|0.6b|0.6b-zh-tw-q8 [RECORDING ...]]"
model=1.7b
if [[ $# -ge 5 && $4 == --model ]]; then model=$5; elif [[ $# -ne 3 ]]; then echo "$usage" >&2; exit 2; fi
case $model in 1.7b) prefix=qwen3 ;; 0.6b) prefix=qwen3-0.6b ;; 0.6b-zh-tw-q8) prefix=qwen3-0.6b-zh-tw-q8 ;; *) echo "$usage" >&2; exit 2 ;; esac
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
    echo "== Qwen3-ASR $model, --language $language"
    /usr/bin/time -l -o "$runs/$prefix-$language.time" \
        uv run --locked --project "$here" python "$here/run.py" "$fixtures" "$runs/$prefix-$language" \
            --language "$language" --model "$model"
done
for language in declared auto; do
    uv run --locked --project "$synth" python "$synth/score_transcripts.py" "$fixtures" "$runs/$prefix-$language" \
        --output "$runs/$prefix-$language-scores.json"
    uv run --locked --project "$synth" python "$synth/score_recognizer.py" "$fixtures" "$collection" \
        "$runs/$prefix-$language" "$runs/$prefix-$language-scores.json" --output "$runs/$prefix-$language-rule.json"
done
number=0
recordings="$runs/$prefix-recordings"
low=()
if [[ ${LOW_MEMORY:-} == 1 ]]; then recordings+=-low-memory; low=(--low-memory); fi
for recording in "${@:6}"; do
    number=$((number + 1))
    dest="$recordings/$number"
    [[ -f "$dest/done" ]] && continue
    echo "== Qwen3-ASR $model, recording $number"
    rm -rf "$dest" && mkdir -p "$dest"
    ffmpeg -nostdin -y -loglevel error -i "$recording" -ac 1 -ar 16000 -c:a pcm_f32le "$dest/audio.wav"
    # The environment's Python directly, not uv run: /usr/bin/time reports only the process it starts.
    /usr/bin/time -l -o "$dest/time.txt" "$here/.venv/bin/python" "$here/memory.py" "$dest/audio.wav" "$dest" --model "$model" \
        ${low[@]+"${low[@]}"}
    rm "$dest/audio.wav" && touch "$dest/done"
done
[[ $number -eq 0 ]] || python3 "$here/memory.py" --summary "$recordings"
echo "Rule results are in $runs/$prefix-declared-rule.json and $runs/$prefix-auto-rule.json. No hand step."
