#!/bin/bash
# Prepare everything run.sh needs: the environment and the pinned Qwen3.5 9B. Needs the network.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
uv sync --locked --project "$here"
(cd "$here" && .venv/bin/python -c "
from huggingface_hub import snapshot_download
from run import MODEL_REPO, MODEL_REVISION
print(MODEL_REPO, snapshot_download(repo_id=MODEL_REPO, revision=MODEL_REVISION))")
echo "setup complete; next: $here/run.sh REAL AUDIO8 OUT"
