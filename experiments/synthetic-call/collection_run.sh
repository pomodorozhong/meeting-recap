#!/bin/bash
# Run the whole 17-recording comparison up to the hand grading, one model at a time.
# Usage: collection_run.sh FIXTURES RESULTS [--plan | --step NAME | --resume]
# Each finished step writes RESULTS/<step>.done; --resume runs, in order, the steps that lack one. A step that
# stopped partway keeps its finished units (a model on a call, a recap cell) and redoes the rest.
set -eu
usage="usage: collection_run.sh FIXTURES RESULTS [--plan | --step NAME | --resume]"
[[ $# -ge 2 ]] || { echo "$usage" >&2; exit 2; }
fixtures=$1
results=$2
mode=${3:-}
resume=""
[[ "$mode" != --resume ]] || resume=--resume
step=${4:-}
case "$mode" in
    "" | --plan | --resume) [[ $# -le 3 ]] || { echo "$usage" >&2; exit 2; };;
    --step) [[ $# -eq 4 ]] || { echo "$usage" >&2; exit 2; };;
    *) echo "$usage" >&2; exit 2;;
esac
steps="decode recaps diarize split turns replays scores"
cases="onboarding english-audit silence handoff stocktake localization scheduling design logistics english-handoff english-design english-training english-tabletop english-committee handoff-channel logistics-overlap script"
root=$(cd "$(dirname "$0")/../.." && pwd)
synth="$root/experiments/synthetic-call"
pipe="$root/experiments/pipelines/whisper-sortformer"
python="$synth/.venv/bin/python"
pipe_python="$pipe/.venv/bin/python"

if [[ "$mode" = --plan ]]; then
    printf '%s\n' $steps
    exit 0
fi
case "$results" in /*) ;; *) echo "RESULTS must be an absolute path" >&2; exit 2;; esac
[[ -d "$fixtures" ]] || { echo "no fixtures folder: $fixtures" >&2; exit 2; }
fixtures=$(cd "$fixtures" && pwd)
if [[ "$mode" = --step ]]; then
    case " $steps " in *" $step "*) ;; *) echo "unknown step: $step (one of: $steps)" >&2; exit 2;; esac
    if [[ "$step" = decode ]]; then
        [[ ! -e "$results" ]] || { echo "--step decode creates RESULTS; choose a new folder" >&2; exit 2; }
    else
        [[ -d "$results" ]] || { echo "no RESULTS folder: $results; run the decode step first" >&2; exit 2; }
    fi
elif [[ "$mode" = --resume ]]; then
    [[ -d "$results" ]] || { echo "no RESULTS folder to resume: $results" >&2; exit 2; }
elif [[ -e "$results" ]]; then
    echo "RESULTS already exists; choose a new folder, or continue it with --resume or one step with --step" >&2
    exit 2
fi
for needed in "$python" "$pipe_python" "$root/experiments/mlx/.venv/bin/python" "$pipe/.build/release/fluidaudiocli" \
    "$pipe/.build/release/who-diarize" "$root/experiments/diarization/.build/release/diarexp"; do
    [[ -e "$needed" ]] || { echo "missing $needed; run experiments/synthetic-call/collection_setup.sh first" >&2; exit 2; }
done

need() {  # need STEP FROM CASE FILE...: stop before running STEP if an earlier step's output is missing
    local step=$1 from=$2 case=$3 file
    shift 3
    for file in "$@"; do
        [[ -e "$results/$case/$file" ]] || {
            echo "step $step needs $case/$file, written by the $from step; run the steps in order ($steps)" >&2
            exit 2
        }
    done
}

need_recap() {  # need_recap CASE ARM: a recap cell's summary, or the record of its failure
    [[ -e "$results/$1/$2.failed.json" ]] || need scores recaps "$1" "$2/summary.json"
}

check_inputs() {
    local step=$1 case
    case "$step" in
        recaps) for case in onboarding english-audit silence; do need recaps decode $case input.sha256; done;;
        diarize | split) for case in $cases; do need $step decode $case input.sha256 audio.wav; done;;
        turns)
            for case in $cases; do
                [[ $case = silence ]] && continue
                need turns decode $case input.sha256 whisper.json breeze.json turbo.json
                need turns diarize $case who.json sortformer.json weights.json
            done;;
        replays)
            for case in onboarding english-audit; do
                need replays recaps $case fast/asr.json fast/diarization.json fast/audio.wav fast/speakers.json
            done
            need replays decode english-training turbo.json audio.wav
            need replays diarize english-training who.json;;
        scores)
            for case in $cases; do
                need scores decode $case input.sha256 audio.wav whisper.json turbo.json breeze.json
                need scores diarize $case who.json sortformer.json
                need scores split $case split/spans.json
                [[ $case = silence ]] || need scores turns $case turn-order.json
            done
            need scores diarize onboarding weights.json
            for case in onboarding english-audit; do
                for arm in pipeline exact fast; do need_recap $case $arm; done
            done
            need scores recaps silence pipeline/summary.json  # the control must finish
            need scores replays onboarding pause-pipeline/asr.json pause-pipeline/turns.json segment-lines/turns.json
            need scores replays english-audit segment-pipeline/turns.json segment-lines/turns.json
            need scores replays english-training original-lines/turns.json segment-lines/turns.json;;
    esac
}

lines() {  # lines CASE ASR DIARIZATION AUDIO OUT [compare_lines options]
    local case=$1 asr=$2 diarization=$3 audio=$4 out=$5
    shift 5
    # No model runs here, so a folder left by a stopped attempt is simply made again.
    [[ ! -e "$results/$case/$out" ]] || rm -r -- "$results/$case/$out"
    "$pipe_python" "$pipe/compare_lines.py" "$results/$case/$asr" "$results/$case/$diarization" "$results/$case/$audio" \
        "$results/$case/$out" "$@"
}

replay() {  # replay AUDIO OUT [options]: continue a folder a stopped attempt left, keeping its finished stages
    local audio=$1 out=$2
    shift 2
    if [[ -e "$out" ]]; then set -- "$@" --resume; fi
    "$pipe_python" "$pipe/recap.py" run "$audio" "$out" "$@"
}

replays() {
    export HF_HUB_OFFLINE=1
    replay "$fixtures/onboarding/call.wav" "$results/onboarding/pause-pipeline" \
        --diarizer who --split-digital-pauses --no-summary
    replay "$fixtures/english-audit/call.wav" "$results/english-audit/segment-pipeline" \
        --asr turbo-q4 --diarizer who --language en --keep-asr-segments --no-summary
    for case in english-audit onboarding; do
        lines "$case" fast/asr.json fast/diarization.json fast/audio.wav segment-lines \
            --keep-segments --speakers "$results/$case/fast/speakers.json"
    done
    lines english-training turbo.json who.json audio.wav original-lines
    lines english-training turbo.json who.json audio.wav segment-lines \
        --keep-segments --speakers "$results/english-training/original-lines/speakers.json"
}

run_step() {
    check_inputs "$1"
    echo "== $1"
    case "$1" in
        decode) "$synth/collection_decode.sh" "$fixtures" "$results" $resume;;
        recaps | diarize | split | turns) "$python" "$synth/collection_followup.py" "$fixtures" "$results" "$1";;
        replays) replays;;
        scores) "$python" "$synth/collection_scores.py" "$fixtures" "$results" > "$results/scores.json";;
    esac
    touch "$results/$1.done"
}

if [[ "$mode" = --step ]]; then
    run_step "$step"
    exit 0
fi
for name in $steps; do
    if [[ "$mode" = --resume && -e "$results/$name.done" ]]; then echo "== $name: already done, skipping"; continue; fi
    run_step "$name"
done
cat <<DONE
Measurements are in $results/scores.json. Timings will differ from the committed results.
Hand step left: grade the recaps against the fixed checks in the experiment summary. New text can't inherit an earlier judgment.
DONE
