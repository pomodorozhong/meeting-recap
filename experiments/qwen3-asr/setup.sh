#!/bin/bash
# Install the pinned environment and download the pinned Qwen3-ASR (1.7B and 0.6B) and forced-aligner snapshots (needs
# the network once; run.py then runs offline). Plans: docs/experiments/2026-12-01-qwen3-asr-synthetic.md (1.7B) and
# docs/experiments/2026-12-04-qwen3-asr-0.6b-synthetic.md (0.6B).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
uv sync --locked --project "$here"
uv run --locked --project "$here" python -c "
import sys; sys.path.insert(0, '$here')
import run
for pin in (*run.MODELS.values(), run.ALIGNER):
    print(pin['repository'], run.snapshot(pin))
"
