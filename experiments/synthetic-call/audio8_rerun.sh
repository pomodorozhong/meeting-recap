#!/bin/bash
# Rerun every experiment published on the synthetic collection on its Audio8 voices (decision 26), one model
# process at a time, up to the hand grading. Plan and results: docs/experiments/2026-11-30-audio8-collection-reruns.md.
#
#   experiments/synthetic-call/audio8_rerun.sh FIXTURES OUT [STEP ...]
#
# FIXTURES is the Audio8 collection, verified against reference/collection-sha256.json; OUT is a new absolute path
# outside Git. With no STEP, every step runs in this order: collection turbo-pause pairs lfm3 who-stability
# small-recap-models omlx. Each writes OUT/<step>/ with that experiment's own entry point, and a step whose
# OUT/<step>.done exists is skipped, so a failed run can be resumed by running the script again. A failed step's
# folder is continued where its entry point can do that (collection, pairs, lfm3, small-recap-models keep their
# finished work); the others (turbo-pause, who-stability, omlx) need a new folder, so the failed attempt's is moved
# aside to OUT/<step>.failed-<time>/ and the step starts again. A step that fails doesn't stop the others: the
# script runs every chosen step, then lists the failed ones and exits 1. Run each experiment's setup first (the summary's
# Reproduce table lists them).
set -eu
steps="collection turbo-pause pairs lfm3 who-stability small-recap-models omlx"
[[ $# -ge 2 ]] || { echo "usage: $0 FIXTURES OUT [STEP ...] (steps: $steps)" >&2; exit 2; }
fixtures=$1
out=$2
shift 2
chosen=${*:-$steps}
for step in $chosen; do
    case " $steps " in *" $step "*) ;; *) echo "unknown step: $step (one of: $steps)" >&2; exit 2;; esac
done
case "$out" in /*) ;; *) echo "OUT must be an absolute path" >&2; exit 2;; esac
root=$(cd "$(dirname "$0")/../.." && pwd)
synth="$root/experiments/synthetic-call"
fixtures=$(cd "$fixtures" && pwd)
mkdir -p "$out"
if git -C "$out" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "OUT is inside a Git checkout; choose a folder outside Git" >&2
    exit 2
fi
uv run --locked --project "$synth" python "$synth/collection.py" "$fixtures" --check

run_step() {
    local step=$1
    echo "== $step"
    case "$step" in
        turbo-pause | who-stability | omlx)  # these start from an empty folder; keep a failed attempt's for reading
            if [[ -e "$out/$step" ]]; then
                local aside
                aside="$out/$step.failed-$(date +%Y%m%d-%H%M%S)"
                mv -- "$out/$step" "$aside"
                echo "moved the failed attempt aside to $aside"
            fi ;;
    esac
    case "$step" in
        collection)  # a folder left by a failed run is continued from its first unfinished step
            if [[ -d "$out/collection" ]]; then "$synth/collection_run.sh" "$fixtures" "$out/collection" --resume
            else "$synth/collection_run.sh" "$fixtures" "$out/collection"; fi ;;
        turbo-pause)
            [[ -e "$out/collection.done" ]] || { echo "turbo-pause needs the collection step's split output" >&2; exit 2; }
            uv run --project "$synth" "$synth/turbo_pause_check.py" "$fixtures" "$out/turbo-pause" \
                "$out/collection/onboarding/split/turbo.json" ;;
        pairs) uv run --project "$synth" "$synth/collection_recap_pairs.py" "$fixtures" "$out/pairs" ;;
        lfm3) "$root/experiments/lfm3-audio/run.sh" "$fixtures" "$out/lfm3" ;;
        who-stability) "$root/experiments/who-stability/run.sh" "$fixtures" "$out/who-stability" ;;
        small-recap-models) "$root/experiments/small-recap-models/run.sh" "$fixtures" "$out/small-recap-models" ;;
        omlx) "$root/experiments/omlx/run.sh" "$fixtures" "$out/omlx" ;;
    esac
}

failed=""
for step in $chosen; do
    if [[ -e "$out/$step.done" ]]; then echo "== $step: already done, skipping"; continue; fi
    started=$(date +%s)
    # The subshell inherits `set +e`, so it turns `set -e` back on itself. Keep it a plain statement: bash ignores
    # `set -e` in anything run as an `if` or `||` condition, subshells included, so a failed command would go unseen.
    set +e
    (set -e; run_step "$step")
    status=$?
    set -e
    if [[ $status -eq 0 ]]; then
        echo "$(( $(date +%s) - started )) s" > "$out/$step.done"
        echo "== $step done in $(cat "$out/$step.done")"
    else
        echo "== $step failed (exit $status)"
        failed="$failed $step"
    fi
done
if [[ -n "$failed" ]]; then
    echo "Failed steps:$failed. Read their output above; each reruns with: $0 FIXTURES OUT$failed" >&2
    exit 1
fi
echo "Hand steps left: grade the recaps (the summary's Grading section), then each experiment's report:"
echo "  uv run --project $synth $synth/collection_recap_pairs.py $fixtures $out/pairs --serve"
echo "  uv run --project $root/experiments/small-recap-models $root/experiments/small-recap-models/scores.py $out/small-recap-models"
