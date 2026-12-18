"""Full Whisper's memory, three ways at once (#54).

  recognizer_memory.py long FIXTURES OUT.wav [--minutes 60]
      Join the collection's Mandarin calls, in order and repeated, into one 16 kHz float WAV of at least that length.
  recognizer_memory.py transcribe WAV OUT.json [--cap BYTES]
      Transcribe as experiments/mlx/run.py does (the runner both reports used: pinned full Whisper, Mandarin, word
      timestamps, no previous-text conditioning), with MLX's buffer cache uncapped or capped, and record MLX's own
      peak. Run it under /usr/bin/time -l for the process's maximum resident set and peak footprint.
  recognizer_memory.py table OUT
      Print each run's three figures from OUT/<recording>/<setting>.{json,time}.
"""
import argparse
import json
from pathlib import Path
import re
import time

MODEL = ("mlx-community/whisper-large-v3-mlx", "49e6aa286ad60c14352c404340ded53710378a11")
MANDARIN = ("script", "handoff", "logistics", "stocktake", "scheduling", "design", "onboarding", "localization")
GB = 1e9


def long_recording(fixtures, out, minutes=60):
    import numpy as np
    import soundfile as sf

    parts = []
    for name in MANDARIN:
        samples, rate = sf.read(Path(fixtures) / name / "call.wav", dtype="float32")
        if rate != 16000 or samples.ndim != 1:
            raise ValueError(f"{name}/call.wav is not 16 kHz mono")
        parts.append(samples)
    joined, total = [], 0
    while total < minutes * 60 * 16000:
        for part in parts:
            joined.append(part)
            total += len(part)
    sf.write(out, np.concatenate(joined), 16000, subtype="FLOAT")
    return total / 16000


def transcribe(wav, out, cap=None):
    import mlx.core as mx
    import mlx_whisper
    from huggingface_hub import snapshot_download

    if cap is not None:
        mx.set_cache_limit(cap)
    path = snapshot_download(MODEL[0], revision=MODEL[1])
    started = time.time()
    result = mlx_whisper.transcribe(str(wav), path_or_hf_repo=path, language="zh", task="transcribe",
                                    word_timestamps=True, condition_on_previous_text=False)
    record = {"model": "@".join(MODEL), "mlx_cache_limit_bytes": cap, "elapsed_seconds": time.time() - started,
              "mlx_peak_bytes": int(mx.get_peak_memory()), "segments": len(result["segments"])}
    Path(out).write_text(json.dumps(record, indent=1) + "\n")


def time_figures(path):
    """Maximum resident set and peak footprint, in bytes, from macOS's /usr/bin/time -l."""
    text = Path(path).read_text()
    found = {}
    for key, label in (("max_rss", "maximum resident set size"), ("footprint", "peak memory footprint")):
        match = re.search(rf"^\s*(\d+)\s+{label}$", text, re.M)
        found[key] = int(match.group(1)) if match else None
    return found


def table(out):
    lines = ["| Recording | Setting | Seconds | Max RSS (GB) | Peak footprint (GB) | MLX peak (GB) |",
             "| --- | --- | ---: | ---: | ---: | ---: |"]
    for record_path in sorted(Path(out).glob("*/*.json")):
        timing = record_path.with_suffix(".time")
        if not timing.is_file():
            continue
        record = json.loads(record_path.read_text())
        figures = time_figures(timing)
        lines.append(f"| {record_path.parent.name} | {record_path.stem} | {record['elapsed_seconds']:.0f} | "
                     f"{figures['max_rss'] / GB:.2f} | {figures['footprint'] / GB:.2f} | "
                     f"{record['mlx_peak_bytes'] / GB:.2f} |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    joined = commands.add_parser("long")
    joined.add_argument("fixtures", type=Path)
    joined.add_argument("out", type=Path)
    joined.add_argument("--minutes", type=float, default=60)
    one = commands.add_parser("transcribe")
    one.add_argument("wav", type=Path)
    one.add_argument("out", type=Path)
    one.add_argument("--cap", type=int)
    shown = commands.add_parser("table")
    shown.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.command == "long":
        print(f"{long_recording(args.fixtures, args.out, args.minutes) / 60:.1f} minutes")
    elif args.command == "transcribe":
        transcribe(args.wav, args.out, args.cap)
    else:
        print(table(args.out))


if __name__ == "__main__":
    main()
