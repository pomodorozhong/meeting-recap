#!/bin/bash
# Full Whisper on the 14 independent scripts with word timestamps and temperature changed one at a time (#55).
#   decoding_settings_run.sh FIXTURES OUT
# FIXTURES is a collection built by collection.py (either voices); OUT is an absolute folder outside Git. Each setting
# goes to OUT/<setting>/<call>/asr.json and is scored into OUT/<setting>/scores.json. A rerun on the same OUT reuses
# every transcript already written, so a stopped run resumes.
set -eu
if [[ $# -ne 2 ]]; then echo "usage: $0 FIXTURES OUT" >&2; exit 2; fi
fixtures=$(cd "$1" && pwd)
out=$2
case "$out" in /*) ;; *) echo "use an absolute results folder outside Git" >&2; exit 2;; esac
if git -C "$(dirname "$out")" rev-parse --git-dir >/dev/null 2>&1; then
    echo "use a results folder outside Git" >&2; exit 2
fi
synth=$(cd "$(dirname "$0")" && pwd)
python=("uv" "run" "--locked" "--project" "$synth" "python")
export HF_HUB_OFFLINE=1
mkdir -p "$out"
# setting name, then transcribe_collection.py's options
settings=("baseline" "word-timestamps --word-timestamps" "pipeline --word-timestamps --temperature-fallback")
for entry in "${settings[@]}"; do
    read -r name options <<<"$entry"
    echo "== $(date '+%F %T') $name"
    start=$(date +%s)
    # shellcheck disable=SC2086
    "${python[@]}" "$synth/transcribe_collection.py" "$fixtures" "$out/$name" $options
    echo "$(( $(date +%s) - start ))" > "$out/$name/seconds"
    "${python[@]}" "$synth/score_transcripts.py" "$fixtures" "$out/$name" --output "$out/$name/scores.json"
done
"${python[@]}" "$synth/decoding_settings_table.py" "$out"
