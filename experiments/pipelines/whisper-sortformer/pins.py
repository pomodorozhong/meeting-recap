"""Pinned models, and loading an exact Hugging Face snapshot."""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WHISPER_REPO = "mlx-community/whisper-large-v3-mlx"
WHISPER_REVISION = "49e6aa286ad60c14352c404340ded53710378a11"
ASR_MODELS = {
    "large-v3": (WHISPER_REPO, WHISPER_REVISION),
    "turbo-q4": ("mlx-community/whisper-large-v3-turbo-q4", "660c343bbf4e52ac257f0b7d952e5388e6f93bef"),
    # #136: Qwen3-ASR 0.6B through mlx-qwen3-asr, with its forced aligner for word times (QWEN_ALIGNER), pinned as in
    # experiments/qwen3-asr, whose test it passed (#113, #125). 1.7B is left out: it peaks over 9 GB on a 79-minute call.
    "qwen3-asr-0.6b": ("Qwen/Qwen3-ASR-0.6B", "5eb144179a02acc5e5ba31e748d22b0cf3e303b0"),
}
QWEN_ALIGNER = ("Qwen/Qwen3-ForcedAligner-0.6B", "c7cbfc2048c462b0d63a45797104fc9db3ad62b7")
# mlx-qwen3-asr loads only these files, so the Qwen snapshots are kept to them, as experiments/qwen3-asr does.
QWEN_PATTERNS = ["*.json", "*.safetensors", "*.txt", "*.model"]


def is_qwen(model):
    return model.startswith("qwen3-asr")
# Recap models: name -> (repository, revision, loader), pinned as in experiments/small-recap-models/run.py (a test
# checks they match). recap_model.py runs them; experiments/recap-setups compares them.
RECAP_MODELS = {
    "qwen3.5-9b": ("mlx-community/Qwen3.5-9B-4bit", "8b2b98c00a6b4d291155e4890773ca8f769aee53", "mlx-lm"),
    "gemma4-e2b": ("lmstudio-community/gemma-4-E2B-it-MLX-4bit", "31512dab743c73974a99795270031a6f85072d94", "mlx-lm"),
    "minicpm5-2b": ("openbmb/MiniCPM5-2B-MLX", "c8c072dbfbc5ce9c8faf3fbff9665b86fdc29c62", "mlx-lm"),
    "lfm3-1.7b": ("LiquidAI/LFM3-1.7B-MLX-4bit", "91f34088d6946482cbcae11b85d4657093618c34", "mlx-vlm"),
    "spark-x2.6-4b": ("mlx-community/Spark-X2.6-4B-OptiQ-4bit", "6d83e911abefcbbb9c7c595e6517264f36db03dd", "mlx-lm"),
}
# Qwen3.5 9B, the recap model until decision 28; step 1 of the recap setup search and older experiments compare
# against it.
QWEN_RECAP = "qwen3.5-9b"
QWEN_RECAP_REPO, QWEN_RECAP_REVISION = RECAP_MODELS[QWEN_RECAP][:2]
# The pipeline's recap (decision 28): step 1's fix with one model and setting, each stage under 5 GB. MiniCPM5 2B
# sampled graded best of the setups under 5 GB on step 3's first two calls (8 of 9 facts safe), at a 3.2 to 3.6 GB
# peak in step 2.
RECAP_MODEL, RECAP_SETTING = "minicpm5-2b", "sampled"
RECAP_FIX = "code-merge+loop-stop+split-retry+line-ids+salvage"
SUMMARY_REPO, SUMMARY_REVISION = RECAP_MODELS[RECAP_MODEL][:2]


def swift_revision(identity):
    """A Swift dependency's revision, from Package.resolved, so the pin is written down in one place."""
    pins = json.loads((HERE / "Package.resolved").read_text())["pins"]
    return next(pin["state"]["revision"] for pin in pins if pin["identity"] == identity)


FLUIDAUDIO_REVISION = swift_revision("fluidaudio")
FLUIDAUDIO_CLI = HERE / ".build" / "release" / "fluidaudiocli"
# FluidAudio downloads Sortformer's weights from its model repo's main branch, not a revision, so the
# downloaded files are pinned by digest instead: these are the files the 2026-11-01 baseline ran with.
SORTFORMER_MODELS = Path.home() / "Library/Application Support/FluidAudio/Models/sortformer"
SORTFORMER_SHA256 = "a5cb7e5cdab78f6c0e5deb5dd56783445b72d2a9400f8fdf2611d2c78882e665"
# Who: the SDK revision names the weights (desert-ant-labs/who v0.3.4, Core ML int8), and the digest pins them.
WHO_SDK_REVISION = swift_revision("desert-ant-core")
WHO_WEIGHTS = "desert-ant-labs/who v0.3.4 coreml-int8"
WHO_SHA256 = "b19f4740c7b295686b73fd70c9f9e7fce48f68ac6e996864c128464685cf859f"
WHO_CLI = HERE / ".build" / "release" / "who-diarize"


def who_models():
    """The Who weights folder, outside the checkout; WHO_MODELS overrides the default."""
    return Path(os.environ.get("WHO_MODELS") or Path.home() / "Library/Application Support/meeting-recap/who")


def tree_sha256(folder):
    """One SHA-256 over every file under `folder`: each relative path and its file's SHA-256, in path order."""
    digest = hashlib.sha256()
    for path in sorted(p for p in Path(folder).rglob("*") if p.is_file()):
        file_digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                file_digest.update(block)
        digest.update(f"{path.relative_to(folder).as_posix()}\0{file_digest.hexdigest()}\n".encode())
    return digest.hexdigest()


def diarizer_weights(diarizer):
    """The weights folder a diarizer loads, and the digest it must have."""
    if diarizer == "who":
        return who_models() / "coreml-int8", WHO_SHA256
    return SORTFORMER_MODELS, SORTFORMER_SHA256


def check_weights(diarizer):
    """Refuse weights that are missing or differ from the pinned ones; returns their digest."""
    folder, expected = diarizer_weights(diarizer)
    if not folder.is_dir():
        raise ValueError(f"no {diarizer} weights in {folder}; run `recap.py setup` first")
    actual = tree_sha256(folder)
    if actual != expected:
        raise ValueError(f"the {diarizer} weights in {folder} have SHA-256 {actual}, not the pinned {expected}; "
                         "they may have been updated upstream. Remove the folder and rerun setup, and if the "
                         "digest still differs, the pin needs a new baseline")
    return actual


def snapshot(repo, revision, allow_patterns=None):
    """Local path of the exact revision, named with a ref (`keep`); with HF_HUB_OFFLINE=1 it must already be cached."""
    from huggingface_hub import snapshot_download

    path = snapshot_download(repo_id=repo, revision=revision, allow_patterns=allow_patterns)
    if Path(path).name != revision:
        raise ValueError(f"{repo} snapshot {Path(path).name} does not match the pinned revision {revision}")
    try:
        keep(path)
    except OSError as error:  # a read-only cache must not stop a run that used to work; prune just won't spare it
        print(f"warning: could not write the {keep_ref(revision)} ref for {repo}, so `hf cache prune` may delete "
              f"this snapshot: {error}", file=sys.stderr)
    return path


# #138: a download by commit hash writes no ref (only a branch or tag name gets one, such as refs/main), so
# `hf cache prune` counts the snapshot as detached and deletes it. A ref of the project's own keeps it. One ref per
# pinned revision, so two experiments that pin different revisions of one repository keep both.
KEEP_REF_PREFIX = "meeting-recap-"
COMMIT_HASH = re.compile(r"[0-9a-f]{40}")


def keep_ref(revision):
    return KEEP_REF_PREFIX + revision[:12]


def keep(path):
    """Write refs/meeting-recap-<short hash> beside the cached snapshot at `path`; returns the ref's path.

    The ref is a file in the repository's cache folder (`models--<org>--<name>/refs/`) holding the commit hash, as
    huggingface_hub writes refs/main. That layout has no public API, so a test checks that the library's cache scan
    reads the ref and its prune keeps the snapshot. Removing the model on purpose with `hf cache rm` deletes the ref too.
    """
    snapshot_path = Path(path)
    revision = snapshot_path.name
    if snapshot_path.parent.name != "snapshots" or not COMMIT_HASH.fullmatch(revision) or not snapshot_path.is_dir():
        raise ValueError(f"{snapshot_path} is not a cached Hugging Face snapshot (<repo>/snapshots/<commit hash>)")
    ref = snapshot_path.parent.parent / "refs" / keep_ref(revision)
    if ref.is_file() and ref.read_text() == revision:
        return ref
    ref.parent.mkdir(exist_ok=True)
    # No trailing newline: the cache scan compares the file's whole text with the snapshot folder's name. Written in
    # the repository folder, outside refs/ (the scan reads every file there as a ref, so a leftover would hide the
    # repository from `hf cache`), and renamed over the ref on the same filesystem, so a reader never sees half a ref.
    partial = ref.parent.parent / f".{ref.name}.{os.getpid()}.partial"
    partial.write_text(revision)
    partial.replace(ref)
    return ref


# MLX keeps freed buffers in a cache that by default may grow to the GPU's recommended working set (12.7 GB on a
# 16 GB Mac), and the process's memory footprint counts it: uncapped, Turbo's recognition of a 50-minute call peaked at
# 11.3 GB with 2.8 GB in use. A 1 GB cap brought that to 2.9 GB at the same speed (no cache at all was slower).
MLX_CACHE_LIMIT_BYTES = 1_000_000_000


def limit_mlx_cache():
    """Cap MLX's buffer cache; call it in each process before a model loads. Returns the cap for the record."""
    import mlx.core as mx

    mx.set_cache_limit(MLX_CACHE_LIMIT_BYTES)
    return MLX_CACHE_LIMIT_BYTES


def mlx_peak_bytes():
    import mlx.core as mx

    peak = getattr(mx, "get_peak_memory", None) or mx.metal.get_peak_memory
    return int(peak())
