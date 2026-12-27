"""Time and peak memory of Qwen3-ASR and its aligner on one recording, with no language given (#154).

Usage: experiments/qwen3-asr/.venv/bin/python experiments/qwen3-asr/memory.py AUDIO DEST --model 0.6b-zh-tw-q8 [--low-memory]
       python3 experiments/qwen3-asr/memory.py --summary FOLDER
run.sh starts the first form once per recording under /usr/bin/time -l, whose report it keeps as DEST/time.txt, then the
second, which prints one line per recording. DEST/asr.json holds the transcript, in run.py's shape. The lines printed
hold no text from it.
"""
import argparse
import json
import os
from pathlib import Path
import re
import time

import run

GB = 1e9
# With --low-memory: half of run.py's cap. Neither this nor the load order changes the text or the word times.
LOW_MEMORY_CACHE_LIMIT_BYTES = 500_000_000


def load_aligner_first(mx, aligner):
    """Load the aligner before anything else, keeping no freed buffers. The package loads it at the first aligned chunk
    and holds its weights twice while it casts them, which on top of the loaded recognizer is the process's peak."""
    mx.set_cache_limit(0)
    aligner._ensure_loaded()
    mx.clear_cache()


def measure(audio_path, dest, model, low_memory=False):
    os.environ["HF_HUB_OFFLINE"] = "1"
    import mlx.core as mx
    import soundfile as sf
    from mlx_qwen3_asr import ForcedAligner, transcribe

    cache_limit = LOW_MEMORY_CACHE_LIMIT_BYTES if low_memory else run.MLX_CACHE_LIMIT_BYTES
    audio, rate = sf.read(audio_path, dtype="float32")
    if rate != run.RATE or audio.ndim != 1:
        raise ValueError("expected 16 kHz mono")
    pin = run.MODELS[model]
    model_path, aligner = run.snapshot(pin), ForcedAligner(run.snapshot(run.ALIGNER))
    if low_memory:
        load_aligner_first(mx, aligner)
    mx.set_cache_limit(cache_limit)
    started = time.monotonic()
    result = transcribe(audio, model=model_path, forced_aligner=aligner, return_timestamps=True, return_chunks=True,
                        language=None)
    elapsed = round(time.monotonic() - started, 2)
    payload = {**run.report(result, "auto", "zh"), "model": pin, "aligner": run.ALIGNER,
               "audio_seconds": round(len(audio) / rate, 3), "elapsed_seconds": elapsed,
               "peak_memory_gb": round(mx.get_peak_memory() / GB, 2),
               "mlx_cache_limit_bytes": cache_limit, "aligner_loaded_first": low_memory}
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "asr.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n")


def footprint_gb(report):
    """The peak memory footprint in /usr/bin/time -l's report. Not its resident set, which misses most GPU memory."""
    found = re.search(r"(\d+)\s+peak memory footprint", report)
    if not found:
        raise ValueError("no peak memory footprint in the time report")
    return round(int(found.group(1)) / GB, 2)


def row(folder):
    """One recording's figures. Its peak is the larger of the process's footprint and MLX's own peak."""
    saved = json.loads((folder / "asr.json").read_text())
    footprint = footprint_gb((folder / "time.txt").read_text())
    segments = saved["segments"]
    return {"recording": folder.name, "minutes": round(saved["audio_seconds"] / 60, 1),
            "seconds": saved["elapsed_seconds"], "footprint_gb": footprint, "mlx_peak_gb": saved["peak_memory_gb"],
            "peak_gb": max(footprint, saved["peak_memory_gb"]), "characters": len(saved["text"]),
            "chunks": len(segments), "cut_off": sum(s["truncated"] for s in segments),
            "languages": ",".join(sorted({str(s["language"]) for s in segments}))}


def summary(folder):
    done = sorted((p.parent for p in folder.glob("*/done")), key=lambda p: int(p.name))
    rows = [row(p) for p in done]
    if not rows:
        raise ValueError("no finished recordings")
    return "\n".join(["\t".join(rows[0]), *("\t".join(map(str, r.values())) for r in rows)])


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("audio", type=Path, nargs="?")
    parser.add_argument("dest", type=Path, nargs="?")
    parser.add_argument("--model", choices=run.MODELS)
    parser.add_argument("--low-memory", action="store_true", help="load the aligner first and halve MLX's cache cap")
    parser.add_argument("--summary", type=Path, metavar="FOLDER")
    args = parser.parse_args()
    if args.summary:
        print(summary(args.summary))
    elif args.audio and args.dest and args.model:
        measure(args.audio, args.dest, args.model, args.low_memory)
    else:
        parser.error("give AUDIO DEST --model, or --summary FOLDER")


if __name__ == "__main__":
    main()
