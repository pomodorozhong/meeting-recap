#!/bin/bash
# Voice the fourteen collection scripts with LFM3-Audio-2B, then run the English-word gate on handoff.
# Plan and results: docs/experiments/2026-11-27-lfm3-tts-synthetic.md.
#
#   experiments/synthetic-call/lfm3_voice_run.sh OUT
#
# OUT gets <call>/ for each script in the collection's layout, with lfm3-report.json, and handoff/voice-check.json
# from the gate. Calls already voiced are skipped. The Audio8 test (audio8_voice_run.sh) scores this folder turn by
# turn, so keep it if that test will be rerun.
set -eu
[[ $# -eq 1 ]] || { echo "usage: $0 OUT" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1"
out=$(cd "$1" && pwd)
run() { uv run --locked --project "$here" python "$@"; }
# The gate exits 1 both when the voice fails, which is a result, and when it can't run; only a report tells them apart.
gate() {
    rm -f "$1/voice-check.json"
    run "$here/check_voice.py" "$1" && return 0
    [[ -e "$1/voice-check.json" ]] || { echo "the gate did not run on $1" >&2; exit 1; }
}
run "$here/generate_lfm3.py" "$out"
gate "$out/handoff"
echo "Hand step left: listen, for example on the comparison page (compare_voices.py, see the README)."
