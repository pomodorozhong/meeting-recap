#!/bin/bash
# Step 3 of the recap setup search: recap every synthetic call with each recap setting step 3 grades, for blind
# grading. Plan: docs/experiments/2026-12-01-recap-setups-by-budget.md (step 3). Run setup.sh and the pipeline's setup
# (see this folder's README) first.
#
#   experiments/recap-setups/step3.sh FIXTURES OUT
#
# FIXTURES is the verified Audio8 collection (one folder per call with its call.wav and manifest.json, as
# experiments/synthetic-call/collection.py writes it); OUT is a folder outside the repository. For each call it runs
# the pipeline with Turbo and Who in the call's spoken language (stopping after the transcript) into
# OUT/<call>/turbo-q4-who/, then each of SETTINGS below on that transcript, each in its own process under
# /usr/bin/time -l, into OUT/<call>/recaps/<model>@<setting>/, with step 1's chosen fix as step 2 uses it. Then the
# same with Qwen3-ASR 0.6B and Who, the language declared, into OUT/<call>/qwen3-asr-0.6b-who/ and its QWEN_SETTINGS
# into OUT/<call>/recaps-qwen3-asr-0.6b-who/<model>@<setting>/. Finished
# transcripts and recaps are skipped, so a stopped run can be started again; a call with an empty transcript gets no
# recaps. Grading is a separate, manual step.
set -u
usage="usage: $0 FIXTURES OUT"
case "${1:-}" in -h|--help) echo "$usage"; exit 0 ;; esac
[ $# -eq 2 ] || { echo "$usage" >&2; exit 2; }
fixtures=$1 out=$2
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
pipeline=$root/experiments/pipelines/whisper-sortformer
case "$out" in /*) ;; *) out=$PWD/$out ;; esac
case "$out/" in "$root"/*) echo "OUT must be outside the repository" >&2; exit 2 ;; esac
python="$here/.venv/bin/python"
[ -x "$python" ] || { echo "run $here/setup.sh first" >&2; exit 1; }
[ -x "$pipeline/.build/release/who-diarize" ] || { echo "build the pipeline's who-diarize first (see its README)" >&2; exit 1; }
export HF_HUB_OFFLINE=1  # every model is cached by the setups; a missing one fails instead of downloading
mkdir -p "$out"

# The recap settings step 3 grades on the Turbo transcript (plan change of 2026-12-06): every step 2 setting except the
# ones that failed on every timed call (LFM3 off and sampled, Spark sampled) and the ones over the 30-minute budget
# (Qwen3.5 9B sampled, 52 minutes per hour, and Spark sampled-budget, 51). Plan change of 2026-12-07: the settings
# #134 and #135 added (Gemma4 budget, sampled-budget) join.
SETTINGS="gemma4-e2b off
gemma4-e2b thinking
gemma4-e2b budget
minicpm5-2b off
minicpm5-2b budget
minicpm5-2b sampled
minicpm5-2b sampled-budget
lfm3-1.7b budget
lfm3-1.7b sampled-budget
spark-x2.6-4b off
spark-x2.6-4b budget
qwen3.5-9b off
qwen3.5-9b budget
qwen3.5-9b sampled-budget"
# On the Qwen3-ASR transcript (#136), only the settings that survived step 2 with it (all but Spark budget).
QWEN_SETTINGS=$(grep -v "^spark-x2.6-4b budget$" <<< "$SETTINGS")
TRANSCRIPTS="turbo-q4 recaps SETTINGS
qwen3-asr-0.6b recaps-qwen3-asr-0.6b-who QWEN_SETTINGS"

failed=0
for folder in "$fixtures"/*/; do
    call=$(basename "$folder")
    [ -f "$folder/call.wav" ] || continue
    language=$("$python" -c "import json, sys; print(json.load(open(sys.argv[1])).get('language', 'zh'))" \
        "$folder/manifest.json") || { failed=1; continue; }
    while read -r asr recaps list; do
        dest=$out/$call/$asr-who
        if ! "$python" -c "import json, sys; sys.exit(json.load(open(sys.argv[1])).get('transcript', {}).get('status') != 'completed')" \
            "$dest/stages.json" 2>/dev/null; then
            resume=; [ -f "$dest/run.json" ] && resume=--resume
            echo "== $(date '+%F %T') $call: transcribe with $asr ($language)"
            uv run --locked --project "$pipeline" python "$pipeline/recap.py" run "$folder/call.wav" "$dest" \
                --asr "$asr" --diarizer who --language "$language" --no-summary $resume < /dev/null \
                || { echo "== $call $asr: the transcript failed"; failed=1; continue; }
        fi
        # The `silence` control has no speech, so its transcript is empty and there is nothing to recap.
        if "$python" -c "import json, sys; sys.exit(bool(json.load(open(sys.argv[1]))))" "$dest/turns.json"; then
            echo "== $call $asr: the transcript is empty (no speech); no recaps"
            continue
        fi
        while read -r model setting; do
            recap=$out/$call/$recaps/$model@$setting
            [ -f "$recap/run.json" ] && continue
            mkdir -p "$(dirname "$recap")"
            echo "== $(date '+%F %T') $call $asr $model $setting: recap"
            # A recap that crashes leaves no run.json, so the next run tries it again; the next setting still runs.
            /usr/bin/time -l -o "$recap.time" "$python" "$here/step2.py" recap "$dest" "$recap" \
                --model "$model" --setting "$setting" < /dev/null || { echo "== $call $model $setting: failed"; failed=1; }
        done <<< "${!list}"
    done <<< "$TRANSCRIPTS"
done
echo "== $(date '+%F %T') step 3 recaps written to $out"
exit $failed
