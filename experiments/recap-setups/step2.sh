#!/bin/bash
# Step 2 of the recap setup search: time every setup of one memory budget, and measure its peak memory, on the timed
# hour-long calls. Plan: docs/experiments/2026-12-01-recap-setups-by-budget.md. Run setup.sh and the pipeline's setup
# (see this folder's README) first.
#
#   experiments/recap-setups/run.sh step2 REAL OUT [--budget 5|9] [--check] [--capped-asr DIR ...]
#
# REAL is the folder of the saved real-call pipeline outputs, one folder per call with its audio.wav, numbered as in
# step 1; OUT is a folder outside the repository. For each of step2.py's CALLS it runs the pipeline with each
# recognizer and diarizer of the budget (stopping after the transcript) into OUT/<call>/<recognizer>-<diarizer>/,
# then every recap setting of the budget on the budget's timed transcript, each in its own process under
# /usr/bin/time -l, into OUT/<call>/recaps/<transcript>/<model>@<setting>/. Then costs.py writes
# OUT/costs-<budget>.json. --check reruns each setup that survives on step2.py's CHECK_CALL instead, with its own
# transcript, and rewrites the table. --capped-asr DIR (repeatable) is passed to costs.py, for both the table and the
# check's survivors: it takes the recognizer's peak from reruns with MLX's cache capped (see costs.py). Finished
# stages and recaps are skipped, so a stopped run can be started again. run.sh step2 runs this script.
set -u
usage="usage: run.sh step2 REAL OUT [--budget 5|9] [--check] [--capped-asr DIR ...]"
case "${1:-}" in -h|--help) echo "$usage"; exit 0 ;; esac
[ $# -ge 2 ] || { echo "$usage" >&2; exit 2; }
real=$1 out=$2
shift 2
budget=5 check=false capped=()
while [ $# -gt 0 ]; do
    case "$1" in
        --budget) budget=${2:-}; shift 2 ;;
        --check) check=true; shift ;;
        --capped-asr) [ -n "${2:-}" ] || { echo "$usage" >&2; exit 2; }; capped+=(--capped-asr "$2"); shift 2 ;;
        *) echo "$usage" >&2; exit 2 ;;
    esac
done
case "$budget" in 5|9) ;; *) echo "$usage" >&2; exit 2 ;; esac
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
pipeline=$root/experiments/pipelines/whisper-sortformer
case "$out" in /*) ;; *) out=$PWD/$out ;; esac
case "$out/" in "$root"/*) echo "OUT must be outside the repository: the transcripts quote private calls" >&2; exit 2 ;; esac
python="$here/.venv/bin/python"
[ -x "$python" ] || { echo "run $here/setup.sh first" >&2; exit 1; }
for tool in who-diarize fluidaudiocli; do
    [ -x "$pipeline/.build/release/$tool" ] || { echo "build the pipeline's $tool first (see its README)" >&2; exit 1; }
done
export HF_HUB_OFFLINE=1  # every model is cached by the setups; a missing one fails instead of downloading
mkdir -p "$out"

length() {  # OUT/<call>/call.json: the call's length, which costs.py scales by
    local call=$1 folder=$2
    [ -f "$out/$call/call.json" ] && return 0
    mkdir -p "$out/$call"
    seconds=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$folder/audio.wav") || return 1
    echo "{\"seconds\": $seconds}" > "$out/$call/call.json"
}

transcribe() {  # the pipeline up to the transcript, for one recognizer and diarizer
    local call=$1 folder=$2 recognizer=$3 diarizer=$4
    local dest=$out/$call/$recognizer-$diarizer resume=
    if [ -f "$dest/stages.json" ] && "$python" -c "import json, sys
sys.exit(json.load(open(sys.argv[1])).get('transcript', {}).get('status') != 'completed')" "$dest/stages.json"; then
        return 0
    fi
    [ -f "$dest/run.json" ] && resume=--resume
    echo "== $(date '+%F %T') $call $recognizer $diarizer: transcribe"
    uv run --locked --project "$pipeline" python "$pipeline/recap.py" run "$folder/audio.wav" "$dest" \
        --asr "$recognizer" --diarizer "$diarizer" --no-summary $resume < /dev/null
}

recap() {  # one recap setting on one transcript, in its own process
    local call=$1 transcript=$2 model=$3 setting=$4
    local dest=$out/$call/recaps/$transcript/$model@$setting
    [ -f "$dest/run.json" ] && return 0
    mkdir -p "$(dirname "$dest")"
    echo "== $(date '+%F %T') $call $transcript $model $setting: recap"
    # A recap that crashes leaves no run.json: costs.py counts it as missing, and the next setting still runs.
    /usr/bin/time -l -o "$dest.time" "$python" "$here/step2.py" recap "$out/$call/$transcript" "$dest" \
        --model "$model" --setting "$setting" < /dev/null || echo "== $call $model $setting: the recap process failed"
}

folder_of() {
    "$python" "$here/step2.py" folder "$real" "$1"
}

if [ "$check" = false ]; then
    timed=$("$python" -c "import sys; sys.path.insert(0, '$here'); import step2; print(step2.timed_transcript($budget))") \
        || exit 1
    calls=$("$python" -c "import sys; sys.path.insert(0, '$here'); import step2; print(*step2.CALLS)") || exit 1
    stages=$("$python" "$here/step2.py" stages --budget "$budget") || exit 1
    recaps=$("$python" "$here/step2.py" recaps --budget "$budget") || exit 1
    [ -n "$timed" ] && [ -n "$calls" ] && [ -n "$stages" ] && [ -n "$recaps" ] \
        || { echo "step2.py listed nothing to run" >&2; exit 1; }
    for call in $calls; do
        folder=$(folder_of "$call") || exit 1
        length "$call" "$folder" || exit 1
        while read -r recognizer diarizer; do
            transcribe "$call" "$folder" "$recognizer" "$diarizer" || exit 1
        done <<< "$stages"
        while read -r model setting; do
            recap "$call" "$timed" "$model" "$setting"
        done <<< "$recaps"
    done
else
    call=$("$python" -c "import sys; sys.path.insert(0, '$here'); import step2; print(step2.CHECK_CALL)") || exit 1
    folder=$(folder_of "$call") || exit 1
    length "$call" "$folder" || exit 1
    survivors=$("$python" "$here/step2.py" survivors "$out" --budget "$budget" ${capped[@]+"${capped[@]}"}) || exit 1
    [ -n "$survivors" ] || { echo "no setup survived; nothing to check"; exit 0; }
    while read -r recognizer diarizer model setting; do
        transcribe "$call" "$folder" "$recognizer" "$diarizer" || exit 1
        recap "$call" "$recognizer-$diarizer" "$model" "$setting"
    done <<< "$survivors"
fi
"$python" "$here/costs.py" "$out" --budget "$budget" ${capped[@]+"${capped[@]}"} > "$out/costs-$budget.json" || exit 1
echo "== $(date '+%F %T') wrote $out/costs-$budget.json"
