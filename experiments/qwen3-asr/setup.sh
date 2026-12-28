#!/bin/bash
# Install the pinned environment and download the pinned Qwen3-ASR and forced-aligner snapshots (needs the network once;
# run.py then runs offline). With no argument it downloads every model; name one or more to download only those:
#   experiments/qwen3-asr/setup.sh [1.7b|0.6b|0.6b-zh-tw-q8 ...]
# Plans: docs/experiments/2026-12-01-qwen3-asr-synthetic.md (1.7B) and
# docs/experiments/2026-12-04-qwen3-asr-0.6b-synthetic.md (0.6B).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
uv sync --locked --project "$here"
uv run --locked --project "$here" python -c "
import sys; sys.path.insert(0, '$here')
import run
for pin in (*[run.MODELS[name] for name in sys.argv[1:] or run.MODELS], run.ALIGNER):
    print(pin['repository'], run.snapshot(pin))
" "$@"
