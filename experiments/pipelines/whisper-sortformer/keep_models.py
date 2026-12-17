"""Give every cached Hugging Face snapshot this repository pins a meeting-recap ref, so `hf cache prune` keeps it.

A download by commit hash writes no ref, and prune deletes a snapshot without one (#138). `pins.snapshot` writes the
ref for the pipeline's own downloads; this command does it for snapshots already in the cache, and for the ones the
other experiments download through `snapshot_download` directly. A snapshot counts as pinned when its commit hash
appears in a file the repository tracks under `experiments/`. It only reads the cache and writes refs: nothing
downloads, and no snapshot is changed or removed.

    uv run --project experiments/pipelines/whisper-sortformer experiments/pipelines/whisper-sortformer/keep_models.py
"""
import argparse
from pathlib import Path
import re
import subprocess

import pins

ROOT = pins.HERE.parents[2]
HASH_IN_TEXT = re.compile(r"\b[0-9a-f]{40}\b")


def pinned_revisions(root=ROOT):
    """Every 40-character commit hash in the files git tracks under experiments/."""
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "experiments"], capture_output=True,
                            check=True, text=True).stdout
    revisions = set()
    for name in filter(None, listed.split("\0")):
        try:
            revisions.update(HASH_IN_TEXT.findall((root / name).read_text(errors="ignore")))
        except (FileNotFoundError, IsADirectoryError):
            continue  # deleted in the working tree, or a submodule
    return revisions


def cached_snapshots(cache):
    """(repository folder name, snapshot path) for every snapshot in the hub cache."""
    for snapshot in sorted(Path(cache).glob("*--*/snapshots/*")):
        if snapshot.is_dir() and pins.COMMIT_HASH.fullmatch(snapshot.name):
            yield snapshot.parent.parent.name, snapshot


def keep_pinned(cache, revisions):
    """Write the ref for each cached snapshot whose revision is pinned; returns (repository, revision) kept."""
    kept = []
    for repo_folder, snapshot in cached_snapshots(cache):
        if snapshot.name in revisions:
            pins.keep(snapshot)
            kept.append((repo_folder.split("--", 1)[1].replace("--", "/"), snapshot.name))
    return kept


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cache-dir", help="Hugging Face hub cache (default: the one huggingface_hub uses, "
                                            "from HF_HUB_CACHE or HF_HOME)")
    args = parser.parse_args()
    if args.cache_dir:
        cache = Path(args.cache_dir)
    else:
        from huggingface_hub import constants

        cache = Path(constants.HF_HUB_CACHE)
    if not cache.is_dir():
        raise SystemExit(f"no Hugging Face cache at {cache}")
    kept = keep_pinned(cache, pinned_revisions())
    for repo, revision in kept:
        print(f"kept {repo}@{revision} (refs/{pins.keep_ref(revision)})")
    print(f"{len(kept)} pinned snapshot{'s' if len(kept) != 1 else ''} in {cache} have a meeting-recap ref")


if __name__ == "__main__":
    main()
