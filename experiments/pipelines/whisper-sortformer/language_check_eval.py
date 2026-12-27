"""Test the ASR stage's language check (#53) on a synthetic collection, without transcribing.

Usage: .venv/bin/python language_check_eval.py FIXTURES OUT.json [--asr MODEL]
FIXTURES is a collection built by experiments/synthetic-call/collection.py: one folder per recording, each with
call.wav (16 kHz mono) and manifest.json (its spoken language, Mandarin when absent). For each recording this runs
the check the stage runs after its transcript, with the recording's own language and with the other one, and writes
whether it warned. A recording of digital silence skips recognition, and so the check, as the stage does.
"""
import argparse
import json
from pathlib import Path
import time

import asr_stage
from pins import ASR_MODELS, QWEN_PATTERNS, is_qwen, limit_mlx_cache, mlx_peak_bytes, snapshot


def model_path(model):
    repo, revision = ASR_MODELS[model]
    return snapshot(repo, revision, QWEN_PATTERNS if is_qwen(model) else None)


def evaluate(fixtures, model, check=asr_stage.language_check):
    path = model_path(model)
    rows = {}
    for folder in sorted(p for p in Path(fixtures).iterdir() if (p / "call.wav").is_file()):
        manifest = json.loads((folder / "manifest.json").read_text())
        spoken = manifest.get("language", "zh")
        rate, samples = asr_stage.read_samples(folder / "call.wav")
        if rate != 16000 or samples.ndim != 1:
            raise ValueError(f"{folder.name}/call.wav is not 16 kHz mono")
        if asr_stage.digital_silence(samples):
            rows[folder.name] = {"spoken": spoken, "skipped": "digital_silence"}
            continue
        started = time.monotonic()
        declared = check(samples, rate, spoken, model, path)
        seconds = time.monotonic() - started
        wrong = asr_stage.verdict(declared["windows"], asr_stage.OTHER_LANGUAGE[spoken])  # same windows, other setting
        rows[folder.name] = {"spoken": spoken, "minutes": round(len(samples) / rate / 60, 2),
                             "detected": declared["detected"], "windows": declared["windows"],
                             "error": declared.get("error"), "check_seconds": round(seconds, 2),
                             "warns_when_right": declared["warning"] is not None,
                             "warns_when_wrong": wrong["warning"] is not None}
    return rows


def summary(rows):
    checked = [row for row in rows.values() if "skipped" not in row]
    return {"recordings": len(rows), "checked": len(checked),
            "false_warnings": sorted(name for name, row in rows.items() if row.get("warns_when_right")),
            "missed_wrong_language": sorted(name for name, row in rows.items()
                                            if "skipped" not in row and not row["warns_when_wrong"]),
            "errors": sorted(name for name, row in rows.items() if row.get("error"))}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--asr", choices=ASR_MODELS, default="large-v3")
    args = parser.parse_args()
    limit_mlx_cache()
    rows = evaluate(args.fixtures, args.asr)
    report = {"asr": args.asr, "model": "@".join(ASR_MODELS[args.asr]), "windows": asr_stage.CHECK_WINDOWS,
              "window_seconds": asr_stage.CHECK_SECONDS, "summary": summary(rows), "recordings": rows,
              "mlx_peak_bytes": mlx_peak_bytes()}
    args.output.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")
    print(args.asr, json.dumps(report["summary"]))


if __name__ == "__main__":
    main()
