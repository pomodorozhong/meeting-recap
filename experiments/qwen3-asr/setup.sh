#!/bin/bash
# Install the pinned environment and download the pinned Qwen3-ASR and forced-aligner snapshots (needs the network
# once; run.py then runs offline). Plan: docs/experiments/2026-12-01-qwen3-asr-synthetic.md.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
uv sync --locked --project "$here"
uv run --locked --project "$here" python -c "
import sys; sys.path.insert(0, '$here')
import run
for pin in (run.MODEL, run.ALIGNER):
    print(pin['repository'], run.snapshot(pin))
"
