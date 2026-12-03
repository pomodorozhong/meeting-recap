"""Step 2's table: each setup's time and peak memory for a one-hour call, from the outputs step2.sh saved.

    python3 experiments/recap-setups/costs.py OUT --budget GB

Reads, for each timed call: OUT/<call>/call.json (its length), the pipeline's OUT/<call>/<recognizer>-<diarizer>/
stages.json, and each recap's OUT/<call>/recaps/<transcript>/<model>@<setting>/run.json and its /usr/bin/time -l
report beside it (<model>@<setting>.time). Needs no model, so the table can be rebuilt from the saved outputs.

- **Time** is the sum of the pipeline's stages before the recap (convert, recognizer, diarizer, attach, transcript)
  and the recap process's wall time, scaled to 60 minutes by the call's length. Every recap setting is timed on one
  transcript per call (step2.timed_transcript), and that time stands for the setting on every transcript of the call.
- **Peak memory** is the highest of any stage's, each stage's being the larger of the process's peak footprint and
  MLX's own peak, since the footprint can miss memory the GPU holds. It is not scaled.
- A setup **fits** a cell (memory budget, time budget) when it completes every timed call, its peak is under the
  memory budget and its longest scaled time is under the time budget. It **survives** to the check and step 3 when it
  fits a cell of this run's memory budget, or when it is a model step2.KEPT keeps.
- The **check** reruns each survivor on step2.CHECK_CALL with its own transcript, and reports its peak and time there.
"""
import argparse
import json
from pathlib import Path
import re
import sys

import step2

GB = 10**9
PIPELINE_STAGES = ("convert", "asr", "diarize", "attach", "transcript")
CELLS = {f"{gb} GB, {minutes} min": (gb, minutes) for gb in step2.BUDGETS for minutes in step2.MINUTES}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def time_report(path):
    """Wall seconds and peak footprint from `/usr/bin/time -l`; empty when the file is missing."""
    path = Path(path)
    if not path.is_file():
        return {}
    text, found = path.read_text(), {}
    for key, pattern in (("wall_seconds", r"([\d.]+) real"), ("peak_footprint_bytes", r"(\d+)\s+peak memory footprint")):
        match = re.search(pattern, text)
        if match:
            found[key] = float(match.group(1)) if key == "wall_seconds" else int(match.group(1))
    return found


def stage_peak(record):
    return max(record.get("peak_footprint_bytes") or 0, record.get("mlx_peak_bytes") or 0)


def pipeline_cost(folder):
    """(seconds, peak bytes) of a pipeline transcript's stages, or None while any stage is missing or failed."""
    path = Path(folder) / "stages.json"
    if not path.is_file():
        return None
    stages = read_json(path)
    records = [stages.get(name, {}) for name in PIPELINE_STAGES]
    if any(r.get("status") != "completed" for r in records):
        return None
    return sum(r["seconds"] for r in records), max(stage_peak(r) for r in records)


def recap_cost(folder, name):
    """(seconds, peak bytes, run record) of one recap process, or None when it left no run.json."""
    run_json = Path(folder) / name / "run.json"
    if not run_json.is_file():
        return None
    record = read_json(run_json)
    timing = time_report(Path(folder) / f"{name}.time")
    seconds = timing.get("wall_seconds", record.get("seconds", 0))
    return seconds, max(timing.get("peak_footprint_bytes") or 0, record.get("mlx_peak_bytes") or 0), record


def setup_on_call(out, call, setup, transcript):
    """One setup's cost on one call, with the recap read from `transcript`'s recaps; None while anything is missing."""
    recognizer, diarizer, model, setting = setup
    base = Path(out) / call
    length = read_json(base / "call.json")["seconds"] if (base / "call.json").is_file() else None
    stages = pipeline_cost(base / step2.transcript_name(recognizer, diarizer))
    recap = recap_cost(base / "recaps" / transcript, step2.recap_name(model, setting))
    if length is None or stages is None or recap is None:
        return None
    seconds, peak = stages[0] + recap[0], max(stages[1], recap[1])
    record = recap[2]
    evidence = record.get("evidence") or {}
    return {"seconds": round(seconds, 1), "minutes_per_hour": round(seconds / length * 60, 2),
            "peak_bytes": peak, "completed": record.get("status") == "done", "items": record.get("items"),
            "evidence_dropped": evidence.get("evidence_dropped"), "call_minutes": round(length / 60, 1)}


def fits(summary):
    """The cells a setup fits, from its worst call."""
    if not summary["all_completed"]:
        return []
    return [cell for cell, (gb, minutes) in CELLS.items()
            if summary["peak_bytes"] < gb * GB and summary["worst_minutes_per_hour"] < minutes]


def table(out, budget):
    out = Path(out)
    timed = step2.timed_transcript(budget)
    result = {"budget_gb": budget, "calls": list(step2.CALLS), "timed_transcript": timed, "setups": [],
              "check_call": step2.CHECK_CALL}
    for setup in step2.setups(budget):
        per_call = {call: setup_on_call(out, call, setup, timed) for call in step2.CALLS}
        measured = {c: v for c, v in per_call.items() if v is not None}
        summary = {"setup": list(setup), "calls": per_call, "missing_calls": sorted(set(per_call) - set(measured)),
                   "all_completed": len(measured) == len(per_call) and all(v["completed"] for v in measured.values()),
                   "peak_bytes": max((v["peak_bytes"] for v in measured.values()), default=None),
                   "worst_minutes_per_hour": max((v["minutes_per_hour"] for v in measured.values()), default=None),
                   "evidence_dropped": sum(v["evidence_dropped"] or 0 for v in measured.values())}
        summary["fits"] = fits(summary) if measured else []
        kept = setup[2] in step2.KEPT
        summary["survives"] = kept or any(CELLS[cell][0] == budget for cell in summary["fits"])
        if kept:
            summary["kept_by_owner"] = True
        # The check: this setup on CHECK_CALL, with its own transcript.
        check = setup_on_call(out, step2.CHECK_CALL, setup, step2.transcript_name(setup[0], setup[1]))
        if check is not None:
            check["over_budget"] = check["peak_bytes"] >= budget * GB
            summary["check"] = check
        result["setups"].append(summary)
    result["cells"] = {cell: [s["setup"] for s in result["setups"] if cell in s["fits"]] for cell in CELLS}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--budget", type=int, choices=step2.BUDGETS, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(table(args.out, args.budget), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
