"""Full Whisper and Turbo on the fourteen scripted calls, whole and in quiet-point windows, scored (#109).

Usage: uv run --locked --project experiments/synthetic-call python experiments/synthetic-call/window_check.py
           FIXTURES RUNS

FIXTURES is the verified collection (experiments/synthetic-call/collection.py); RUNS is a folder outside the
repository. For each recognizer (full Whisper and Turbo Q4, as the pipeline pins them) and each mode (`whole`: the
call in one pass; `windows`: windows of at most 30 s, each cut at the quietest 0.1 s of its last 5 s, as the LFM3 run
cut them), it writes RUNS/<recognizer>-<mode>/<call>/asr.json, then scores each run folder with
score_transcripts.py into RUNS/<recognizer>-<mode>/report.json and writes RUNS/summary.json. Calls whose asr.json
exists are skipped, so a stopped run can be started again. Plan: docs/experiments/2026-12-06-whisper-quiet-windows.md.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from collection import SCRIPTS, build, digest, load

HERE = Path(__file__).resolve().parent
RATE = 16000
# The pipeline's pins (experiments/pipelines/whisper-sortformer/pins.py ASR_MODELS).
MODELS = {
    "whisper": {"repository": "mlx-community/whisper-large-v3-mlx",
                "revision": "49e6aa286ad60c14352c404340ded53710378a11"},
    "turbo": {"repository": "mlx-community/whisper-large-v3-turbo-q4",
              "revision": "660c343bbf4e52ac257f0b7d952e5388e6f93bef"},
}
MODES = ("whole", "windows")
SETTINGS = {"temperature": 0.0, "condition_on_previous_text": False, "word_timestamps": False}


def lfm3_windows():
    """The LFM3 run's window cutter (experiments/lfm3-audio/run.py), loaded from its file so both use one rule."""
    spec = importlib.util.spec_from_file_location("lfm3_run", HERE.parent / "lfm3-audio" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.windows, {"window_seconds": module.WINDOW, "cut_search_seconds": module.SEARCH,
                            "cut_frame_seconds": module.FRAME}


def transcribe(fixtures, runs):
    build(fixtures, check_only=True)
    cut, window_settings = lfm3_windows()
    import mlx.core as mx
    import mlx_whisper
    import soundfile as sf
    from huggingface_hub import snapshot_download

    os.environ["HF_HUB_OFFLINE"] = "1"
    for recognizer, pin in MODELS.items():
        pending = [(mode, name) for mode in MODES for name in SCRIPTS
                   if not (runs / f"{recognizer}-{mode}" / name / "asr.json").exists()]
        if not pending:
            continue
        model = snapshot_download(pin["repository"], revision=pin["revision"])
        for mode, name in pending:
            language = load(SCRIPTS[name]).get("language", "zh")
            audio, rate = sf.read(fixtures / name / "call.wav", dtype="float32")
            if rate != RATE or audio.ndim != 1:
                raise ValueError(f"{name}: expected 16 kHz mono")
            bounds = cut(audio) if mode == "windows" else [0, len(audio)]
            mx.reset_peak_memory()
            started = time.monotonic()
            texts, segments = [], []
            for begin, end in zip(bounds, bounds[1:]):
                result = mlx_whisper.transcribe(audio[begin:end], path_or_hf_repo=model, language=language,
                                                task="transcribe", **SETTINGS)
                texts.append(result["text"])
                offset = begin / RATE
                segments.extend({"start": round(s["start"] + offset, 3), "end": round(s["end"] + offset, 3),
                                 "text": s["text"]} for s in result["segments"])
            elapsed = round(time.monotonic() - started, 2)
            joiner = " " if language == "en" else ""
            report = {"text": joiner.join(t.strip() for t in texts), "segments": segments,
                      "audio_sha256": digest(fixtures / name / "call.wav"), "script_sha256": digest(SCRIPTS[name]),
                      "model": pin, "mode": mode, "windows": len(bounds) - 1,
                      "settings": {**SETTINGS, "language": language,
                                   **(window_settings if mode == "windows" else {})},
                      "audio_seconds": round(len(audio) / RATE, 3), "elapsed_seconds": elapsed,
                      "mlx_peak_gb": round(mx.get_peak_memory() / 1e9, 2)}
            out = runs / f"{recognizer}-{mode}" / name
            out.mkdir(parents=True, exist_ok=True)
            temporary = out / "asr.json.partial"
            temporary.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            temporary.rename(out / "asr.json")  # written last, so a stopped call is redone
            print(f"{recognizer} {mode} {name}: {len(bounds) - 1} window(s) in {elapsed:.1f}s", flush=True)


def score(fixtures, runs):
    summary = {}
    for recognizer in MODELS:
        for mode in MODES:
            folder = runs / f"{recognizer}-{mode}"
            subprocess.run([sys.executable, str(HERE / "score_transcripts.py"), str(fixtures), str(folder),
                            "--output", str(folder / "report.json")], check=True, stdout=subprocess.DEVNULL)
            summary[f"{recognizer}-{mode}"] = load(folder / "report.json")
    (runs / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {runs / 'summary.json'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fixtures", type=Path, metavar="FIXTURES")
    parser.add_argument("runs", type=Path, metavar="RUNS")
    args = parser.parse_args()
    runs = args.runs.resolve()
    if HERE.parent.parent in runs.parents:
        parser.error("RUNS must be outside the repository")
    transcribe(args.fixtures, runs)
    score(args.fixtures, runs)


if __name__ == "__main__":
    main()
