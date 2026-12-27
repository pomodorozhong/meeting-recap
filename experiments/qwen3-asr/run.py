"""Transcribe the synthetic collection's fourteen scripted calls with Qwen3-ASR and its forced aligner (#113).

Usage: uv run --locked --project experiments/qwen3-asr python experiments/qwen3-asr/run.py
           FIXTURES RUNS --language declared|auto [--model 1.7b|0.6b|0.6b-zh-tw-q8]
FIXTURES is the verified collection from experiments/synthetic-call/collection.py. Each call is written to
RUNS/<call>/asr.json, in the shape score_transcripts.py reads and with word timestamps in the shape the pipeline's
attach step reads. Calls whose report already exists are skipped. Run setup.sh once first: this runs offline, from
the pinned snapshots only. Plan and results: docs/experiments/2026-12-01-qwen3-asr-synthetic.md, for the 0.6B
model docs/experiments/2026-12-04-qwen3-asr-0.6b-synthetic.md, and for the 8-bit zh-TW fine-tune of the 0.6B (#154)
docs/experiments/2026-12-28-qwen3-asr-0.6b-zh-tw-q8.md.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time

HERE = Path(__file__).resolve().parent
SYNTHETIC = HERE.parent / "synthetic-call"
MODELS = {"1.7b": {"repository": "Qwen/Qwen3-ASR-1.7B", "revision": "7278e1e70fe206f11671096ffdd38061171dd6e5"},
          "0.6b": {"repository": "Qwen/Qwen3-ASR-0.6B", "revision": "5eb144179a02acc5e5ba31e748d22b0cf3e303b0"},
          # 8-bit weights; the package reads the bits from the snapshot's quantization_config.json.
          "0.6b-zh-tw-q8": {"repository": "Maxkuo/Qwen3-ASR-0.6B-zh-TW-mlx-q8",
                            "revision": "c5657d65ce884eaea33aaef61ea922cffb8c3b7e"}}
MODEL = MODELS["1.7b"]
ALIGNER = {"repository": "Qwen/Qwen3-ForcedAligner-0.6B", "revision": "c7cbfc2048c462b0d63a45797104fc9db3ad62b7"}
# The package downloads only these files; the same patterns keep the pinned snapshots to what it loads.
PATTERNS = ["*.json", "*.safetensors", "*.txt", "*.model"]
LANGUAGES = {"zh": "Chinese", "en": "English"}
RATE = 16000
# MLX keeps freed buffers in a cache that counts in the process's footprint and by default may grow to the GPU's
# recommended working set (12.7 GB on a 16 GB Mac). Capped at 1 GB, as in the pipeline's pins.py, which says why.
MLX_CACHE_LIMIT_BYTES = 1_000_000_000
SETTINGS = {"dtype": "float16", "context": "", "decoding": "greedy (the package's only mode)",
            "chunking": "the package's own, about 30 s at low-energy points",
            "max_new_tokens": "the package's duration-aware cap"}
# The same order and folders as experiments/synthetic-call/collection.py.
SCRIPTS = {"script": "script.json", **{name: f"scripts/{name}.json" for name in (
    "handoff", "logistics", "stocktake", "scheduling", "design", "onboarding", "localization",
    "english-audit", "english-handoff", "english-design", "english-tabletop",
    "english-committee", "english-training")}}
# The Audio8 collection (decision 26). This experiment runs on it only.
HASHES = "reference/collection-sha256.json"


def digest(path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def verify(fixtures):
    """Refuse a fixture folder whose audio or scripts differ from the Audio8 collection's committed hashes."""
    expected = json.loads((SYNTHETIC / HASHES).read_text())
    mismatched = [name for name in SCRIPTS if not (fixtures / name / "call.wav").is_file()
                  or digest(fixtures / name / "call.wav") != expected[name]["call.wav"]]
    mismatched += [script for name, script in SCRIPTS.items()
                   if digest(SYNTHETIC / script) != expected[name]["script_sha256"]]
    if mismatched:
        raise ValueError(f"the fixtures don't match the Audio8 collection's hashes: {', '.join(mismatched)}")


def snapshot(pin):
    from huggingface_hub import snapshot_download

    path = snapshot_download(pin["repository"], revision=pin["revision"], allow_patterns=PATTERNS)
    if Path(path).name != pin["revision"]:
        raise ValueError(f"{pin['repository']} resolved to {Path(path).name}, which does not match the pinned "
                         f"revision {pin['revision']}")
    return path


def word(text):
    """The aligner drops punctuation and spaces; give Latin words Whisper's leading space so attached text reads."""
    return " " + text if text[:1].isascii() and text[:1].isalnum() else text


def report(result, language_id, language):
    """asr.json: the text, and one segment per chunk holding the aligned words that start inside it."""
    chunks = result.chunks or []
    words = sorted(result.segments or [], key=lambda w: (w["start"], w["end"]))
    segments = []
    for index, chunk in enumerate(chunks):
        end = chunks[index + 1]["start"] if index + 1 < len(chunks) else float("inf")
        inside = [w for w in words if chunk["start"] <= w["start"] < end or (index == 0 and w["start"] < chunk["start"])]
        segments.append({"start": round(chunk["start"], 3), "end": round(chunk["end"], 3), "text": chunk["text"],
                         "language": chunk["language"], "finish_reason": chunk["finish_reason"],
                         "truncated": chunk["truncated"], "generated_tokens": chunk["generated_tokens"],
                         "max_new_tokens": chunk["max_new_tokens"],
                         "words": [{"word": word(w["text"]), "start": round(w["start"], 3),
                                    "end": round(w["end"], 3)} for w in inside]})
    joiner = " " if language == "en" else ""
    return {"text": joiner.join(c["text"].strip() for c in chunks) if chunks else result.text,
            "detected_language": result.language, "segments": segments,
            "settings": {**SETTINGS, "language_id": language_id,
                         "language": LANGUAGES[language] if language_id == "declared" else None}}


def transcribe(fixtures, runs, language_id, model="1.7b"):
    verify(fixtures)
    pending = [name for name in SCRIPTS if not (runs / name / "asr.json").exists()]
    if not pending:
        print("every call already has a report")
        return
    os.environ["HF_HUB_OFFLINE"] = "1"
    import mlx.core as mx
    import soundfile as sf
    from mlx_qwen3_asr import ForcedAligner, transcribe as qwen

    mx.set_cache_limit(MLX_CACHE_LIMIT_BYTES)

    pin = MODELS[model]
    model_path, aligner_path = snapshot(pin), snapshot(ALIGNER)
    aligner = ForcedAligner(aligner_path)
    for name in pending:
        script = json.loads((SYNTHETIC / SCRIPTS[name]).read_text())
        language = script.get("language", "zh")
        audio, rate = sf.read(fixtures / name / "call.wav", dtype="float32")
        if rate != RATE or audio.ndim != 1:
            raise ValueError(f"{name}: expected 16 kHz mono")
        mx.reset_peak_memory()
        started = time.monotonic()
        result = qwen(audio, model=model_path, forced_aligner=aligner, return_timestamps=True, return_chunks=True,
                      language=LANGUAGES[language] if language_id == "declared" else None)
        elapsed = round(time.monotonic() - started, 2)
        payload = {**report(result, language_id, language), "audio_sha256": digest(fixtures / name / "call.wav"),
                   "script_sha256": digest(SYNTHETIC / SCRIPTS[name]), "model": pin, "aligner": ALIGNER,
                   "audio_seconds": round(len(audio) / RATE, 3), "elapsed_seconds": elapsed,
                   "peak_memory_gb": round(mx.get_peak_memory() / 1e9, 2),
                   "mlx_cache_limit_bytes": MLX_CACHE_LIMIT_BYTES}
        (runs / name).mkdir(parents=True, exist_ok=True)
        (runs / name / "asr.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
        cut = sum(s["truncated"] for s in payload["segments"])
        print(f"{name}: {len(payload['segments'])} chunks, {sum(len(s['words']) for s in payload['segments'])} "
              f"words in {elapsed:.1f}s" + (f", {cut} cut off at the token cap" if cut else ""), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fixtures", type=Path, metavar="FIXTURES")
    parser.add_argument("runs", type=Path, metavar="RUNS")
    parser.add_argument("--language", choices=("declared", "auto"), required=True)
    parser.add_argument("--model", choices=MODELS, default="1.7b")
    args = parser.parse_args()
    transcribe(args.fixtures, args.runs, args.language, args.model)


if __name__ == "__main__":
    main()
