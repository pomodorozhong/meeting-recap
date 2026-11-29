#!/bin/bash
# Run Stage A's recap variants on every saved labeled transcript, then tally the mechanical results.
# Plan and results: docs/experiments/2026-11-04-recap-stage-real-calls.md.
#
#   experiments/recap-stage/run.sh TRANSCRIPTS OUT [--variants A0,A1]
#
# TRANSCRIPTS is a folder of saved labeled transcripts, one <call>.json per call, each a JSON list of lines like
# "[00:01:05] Speaker A: ..." (they are private: keep them in the review dataset). OUT is a folder outside Git.
# Each call's recaps go to OUT/<call>/<variant>/ (see run.py), and the tally of every run.json to
# OUT/scores.json. Variants that already finished are skipped, so a stopped run can be started again.
set -eu
usage="usage: $0 TRANSCRIPTS OUT [--variants A0,A1]"
[[ $# -eq 2 || ( $# -eq 4 && $3 = --variants ) ]] || { echo "$usage" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
[[ -d "$1" ]] || { echo "no transcripts folder: $1" >&2; exit 2; }
transcripts=$(cd "$1" && pwd)
case "$2" in /*) out=$2;; *) out=$PWD/$2;; esac
case "$out/" in "$root"/*) echo "OUT must be outside the repository: the recaps quote private calls" >&2; exit 2;; esac
mkdir -p "$out"
out=$(cd "$out" && pwd)
variants=()
[[ $# -eq 4 ]] && variants=(--variants "$4")
shopt -s nullglob
files=("$transcripts"/*.json)
[[ ${#files[@]} -gt 0 ]] || { echo "no <call>.json transcripts in $transcripts" >&2; exit 2; }
run() { uv run --locked --project "$here" python "$@"; }
for transcript in "${files[@]}"; do
    call=$(basename "$transcript" .json)
    echo "== $call"
    run "$here/run.py" "$transcript" "$out/$call" ${variants[@]+"${variants[@]}"}
done
run "$here/scores.py" "$out" > "$out/scores.json"
echo "wrote $out/scores.json"
echo "Hand steps left, as the plan describes: the screening against Amie, the answer keys and the grading."
