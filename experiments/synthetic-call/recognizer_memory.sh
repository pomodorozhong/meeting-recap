#!/bin/bash
# Full Whisper's maximum resident set, peak footprint and MLX peak, measured together on one short and one long
# synthetic recording (#54).
#   recognizer_memory.sh FIXTURES OUT
# FIXTURES is a collection built by collection.py; OUT is an absolute folder outside Git. Each recording is
# transcribed three ways, one process at a time under /usr/bin/time -l: as experiments/mlx/run.py does with MLX's
# buffer cache uncapped (`uncapped`) and capped at 1 GB (`capped`), and through the pipeline's ASR stage (`pipeline`:
# the 1 GB cap and the spectrogram in blocks). A run with both files is kept, so a stopped run resumes.
set -eu
if [[ $# -ne 2 ]]; then echo "usage: $0 FIXTURES OUT" >&2; exit 2; fi
fixtures=$(cd "$1" && pwd)
out=$2
case "$out" in /*) ;; *) echo "use an absolute results folder outside Git" >&2; exit 2;; esac
if git -C "$(dirname "$out")" rev-parse --git-dir >/dev/null 2>&1; then
    echo "use a results folder outside Git" >&2; exit 2
fi
synth=$(cd "$(dirname "$0")" && pwd)
pipeline=$(cd "$synth/../pipelines/whisper-sortformer" && pwd)
export HF_HUB_OFFLINE=1
"$synth/.venv/bin/python" "$synth/collection.py" --check "$fixtures"
mkdir -p "$out/short" "$out/long"
[[ -e "$out/short/audio.wav" ]] || ffmpeg -nostdin -y -loglevel error -i "$fixtures/script/call.wav" -ac 1 -ar 16000 \
    -c:a pcm_f32le "$out/short/audio.wav"
[[ -e "$out/long/audio.wav" ]] || "$synth/.venv/bin/python" "$synth/recognizer_memory.py" long "$fixtures" "$out/long/audio.wav"
for recording in short long; do
    for setting in uncapped capped pipeline; do
        prefix="$out/$recording/$setting"
        if [[ -s "$prefix.json" && -s "$prefix.time" ]]; then echo "$recording / $setting kept"; continue; fi
        echo "== $(date '+%F %T') $recording / $setting"
        case $setting in
            uncapped) command=("$synth/.venv/bin/python" "$synth/recognizer_memory.py" transcribe "$out/$recording/audio.wav" "$prefix.partial");;
            capped) command=("$synth/.venv/bin/python" "$synth/recognizer_memory.py" transcribe "$out/$recording/audio.wav" "$prefix.partial" --cap 1000000000);;
            pipeline) command=("$pipeline/.venv/bin/python" "$pipeline/asr_stage.py" "$out/$recording/audio.wav" "$prefix.partial" zh large-v3);;
        esac
        /usr/bin/time -l -o "$prefix.time" "${command[@]}" > "$prefix.log" 2>&1
        mv "$prefix.partial" "$prefix.json"
    done
done
"$synth/.venv/bin/python" "$synth/recognizer_memory.py" table "$out" | tee "$out/table.md"
