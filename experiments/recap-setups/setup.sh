#!/bin/bash
# Prepare everything run.sh needs: the environment and every pinned model run.py can use. Needs the network.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
uv sync --locked --project "$here"
(cd "$here" && .venv/bin/python -c "
from huggingface_hub import snapshot_download
from run import MODELS
for repo, revision, _ in MODELS.values():
    print(repo, snapshot_download(repo_id=repo, revision=revision))")
echo "setup complete; next: $here/run.sh REAL AUDIO8 OUT"
