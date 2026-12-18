"""Print the edits per language and per call for each setting of decoding_settings_run.sh (#55).

Usage: decoding_settings_table.py OUT
Reads OUT/<setting>/scores.json, written by score_transcripts.py, and prints Markdown tables.
"""
import json
from pathlib import Path
import sys

SETTINGS = (("baseline", "No word timestamps, temperature zero (component baseline)"),
            ("word-timestamps", "Word timestamps, temperature zero"),
            ("pipeline", "Word timestamps, temperature fallback (the pipeline's)"))


def tables(scores):
    """Markdown: one row per setting with each language's edits and rate, then edits per call."""
    lines = ["| Setting | Mandarin edits (CER) | English edits (WER) |", "| --- | ---: | ---: |"]
    for name, label in SETTINGS:
        if name not in scores:
            continue
        groups = scores[name]["groups"]
        cells = [f"{groups[language]['errors']} ({groups[language]['rate']:.2%})" for language in ("zh", "en")]
        lines.append(f"| {label} | {' | '.join(cells)} |")
    present = [name for name, _ in SETTINGS if name in scores]
    lines += ["", "| Call | Language | " + " | ".join(present) + " |",
              "| --- | --- | " + " | ".join("---:" for _ in present) + " |"]
    calls = scores[present[0]]["calls"]
    for call in sorted(calls, key=lambda c: (calls[c]["language"] != "zh", c)):
        edits = [str(scores[name]["calls"][call]["errors"]) for name in present]
        lines.append(f"| {call} | {calls[call]['language']} | " + " | ".join(edits) + " |")
    return "\n".join(lines)


def main(out):
    scores = {name: json.loads((Path(out) / name / "scores.json").read_text())
              for name, _ in SETTINGS if (Path(out) / name / "scores.json").is_file()}
    if not scores:
        raise SystemExit(f"no scores under {out}")
    print(tables(scores))


if __name__ == "__main__":
    main(*sys.argv[1:])
