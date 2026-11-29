"""Tally Stage A's mechanical results from saved runs, without models.

    uv run --locked --project experiments/recap-stage python experiments/recap-stage/scores.py OUT > OUT/scores.json

OUT is the folder run.sh wrote: OUT/<call>/<variant>/run.json, and notes.json for variants that gave valid notes.
For each variant it counts the calls with valid notes, the calls not run, and how the others failed: a reply cut
off in a chunk or in the merge (its JSON object never closes), a thinking reply still reasoning when it stopped
(no closing </think>), or JSON that closes but is still invalid. For valid notes it counts the items, the items
left with no matching timestamp, and the cited timestamps dropped as matching no line.
"""
import argparse
import json
from pathlib import Path
import sys

SECTIONS = ("topics", "decisions", "action_items", "proposals", "open_questions")


def cut_off(text):
    """Whether the first JSON object in the text stops before it closes, with nothing malformed before the end."""
    start = text.find("{")
    if start < 0:
        return False
    stack, in_string, escaped = [], False, False
    for char in text[start:]:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "{[":
            stack.append("}" if char == "{" else "]")
        elif char in "}]":
            if not stack or stack.pop() != char:
                return False  # malformed, not cut off
            if not stack:
                return False  # the object closed
    return True


def failure(record):
    """How a failed variant ended, from the last reply, which is the one that could not be read."""
    reply = record["replies"][-1]
    text = reply["reply"]
    if record.get("thinking") and "</think>" not in text:
        return "still reasoning at the cap"
    text = text.rsplit("</think>", 1)[-1]
    if cut_off(text):
        return f"cut off in {'the merge reply' if reply['kind'] == 'merge' else 'a chunk reply'}"
    return "invalid JSON, not cut off"


def tally(out):
    variants = {}
    for path in sorted(out.glob("*/*/run.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        call = path.parent.parent.name
        entry = variants.setdefault(record["variant"], {
            "calls": 0, "valid_notes": 0, "not_run": 0, "failed": {},
            "items": 0, "items_without_evidence": 0, "evidence_dropped": 0, "calls_with_dropped_evidence": 0,
            "by_call": {}})
        entry["calls"] += 1
        status = record["status"]
        if status == "done":
            entry["valid_notes"] += 1
            notes = json.loads((path.parent / "notes.json").read_text(encoding="utf-8"))
            entry["items"] += sum(len(notes[key]) for key in SECTIONS)
            entry["items_without_evidence"] += record["evidence"]["items_without_evidence"]
            entry["evidence_dropped"] += record["evidence"]["evidence_dropped"]
            entry["calls_with_dropped_evidence"] += record["evidence"]["evidence_dropped"] > 0
            outcome = "valid notes"
        elif status == "not run":
            entry["not_run"] += 1
            outcome = "not run"
        else:
            outcome = failure(record)
            entry["failed"][outcome] = entry["failed"].get(outcome, 0) + 1
        entry["by_call"][call] = {"outcome": outcome, "chunks": record["chunks"],
                                  "seconds": record.get("seconds"), "mlx_peak_bytes": record.get("mlx_peak_bytes")}
    return variants


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="the folder run.sh wrote")
    args = parser.parse_args(argv)
    variants = tally(args.out)
    if not variants:
        parser.error(f"no <call>/<variant>/run.json under {args.out}")
    json.dump(variants, sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == "__main__":
    main()
