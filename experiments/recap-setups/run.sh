#!/bin/bash
# Step 1 of the recap setup search: recap every input under the baseline and each candidate fix, one fix per
# process, then rebuild the step's table. Plan: docs/experiments/2026-12-01-recap-setups-by-budget.md. Run setup.sh
# first.
#
#   experiments/recap-setups/run.sh REAL AUDIO8 OUT [FIX ...]
#   experiments/recap-setups/run.sh step2 REAL OUT [--budget 5|9] [--check] [--capped-asr DIR ...]
#   experiments/recap-setups/run.sh apple STEP3 OUT [apple.py options]
#
# run.sh is the experiment's one entry point (decision 11): `step2` runs step 2 through step2.sh, which says what it
# takes and writes; `apple` builds the Swift helper and recaps step 3's synthetic transcripts with Apple's on-device
# model (#70; apple.py says what it takes and writes, and the time report goes to OUT/apple.time); anything else runs
# step 1, as follows.
#
# REAL is the folder of the 16 saved real-call pipeline outputs; AUDIO8 is the Audio8 reruns' output folder; OUT is
# a folder outside the repository. With no FIX, the baseline and each single fix run in turn; name fixes (such as
# code-merge+loop-stop) to run those instead. Each fix's recaps go to OUT/<input>/<fix>/ (see run.py) and its
# /usr/bin/time -l report to OUT/<fix>.time; the table goes to OUT/scores.json. Inputs a fix already finished are
# skipped, so a stopped run can be started again. MODEL=<name> recaps with another pinned candidate (see run.py
# --model); give it its own OUT.
set -eu
if [ "${1:-}" = step2 ]; then
    shift
    exec "$(cd "$(dirname "$0")" && pwd)/step2.sh" "$@"
fi
if [ "${1:-}" = apple ]; then
    shift
    here=$(cd "$(dirname "$0")" && pwd)
    [ $# -ge 2 ] || { echo "usage: $0 apple STEP3 OUT [apple.py options]" >&2; exit 2; }
    case "$2/" in "$(cd "$here/../.." && pwd)"/*) echo "OUT must be outside the repository" >&2; exit 2 ;; esac
    [ -x "$here/.venv/bin/python" ] || { echo "run $here/setup.sh first" >&2; exit 1; }
    swift build -c release --package-path "$here/apple" > /dev/null  # offline, a few seconds
    mkdir -p "$2"
    exec /usr/bin/time -l -o "$2/apple.time" "$here/.venv/bin/python" "$here/apple.py" "$@"
fi
usage="usage: $0 REAL AUDIO8 OUT [FIX ...]
       $0 step2 REAL OUT [--budget 5|9] [--check] [--capped-asr DIR ...]
       $0 apple STEP3 OUT [apple.py options]"
case "${1:-}" in -h|--help) echo "$usage"; exit 0 ;; esac
[ $# -ge 3 ] || { echo "$usage" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
real=$1 audio8=$2 out=$3
shift 3
case "$out" in /*) ;; *) out=$PWD/$out ;; esac
case "$out/" in "$root"/*) echo "OUT must be outside the repository: the recaps quote private calls" >&2; exit 2 ;; esac
python="$here/.venv/bin/python"
[ -x "$python" ] || { echo "run $here/setup.sh first" >&2; exit 1; }
model_args=${MODEL:+--model $MODEL}
fixes=${*:-baseline cap-8k code-merge item-limit segments split-lines loop-stop}
# Check every fix's name and every input's lines before any model loads, so a typo fails in seconds, not hours.
for fix in $fixes; do
    "$python" "$here/run.py" "$real" "$audio8" "$out" --fix "$fix" $model_args --check-lines > /dev/null
done
mkdir -p "$out"
export HF_HUB_OFFLINE=1  # setup.sh downloaded the model; a missing one fails instead of downloading
for fix in $fixes; do
    todo=$("$python" "$here/run.py" "$real" "$audio8" "$out" --fix "$fix" $model_args --todo)
    if [ -z "$todo" ]; then
        echo "$fix: already done, skipping"
        continue
    fi
    # time writes to its own file, so run.py's errors stay on the terminal.
    /usr/bin/time -l -o "$out/$fix.time" "$python" "$here/run.py" "$real" "$audio8" "$out" --fix "$fix" $model_args < /dev/null
    grep -E "real|peak memory footprint" "$out/$fix.time" || true
done
"$python" "$here/scores.py" "$out" > "$out/scores.json"
echo "wrote $out/scores.json"
echo "Next, by hand: pick the simplest passing fix or combination from passing_simplest_first (combine single fixes"
echo "with run.sh REAL AUDIO8 OUT a+b if none passes alone), and record it as a change to the plan before step 2."
