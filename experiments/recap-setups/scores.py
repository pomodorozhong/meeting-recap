"""Rebuild step 1's table from the saved runs: per fix, whether it passes the plan's rule, and why not.

    uv run --project experiments/recap-setups experiments/recap-setups/scores.py OUT > scores.json

Reads OUT/<input>/<fix>/run.json and OUT/<fix>.time (from /usr/bin/time -l). Needs no model. The rule, from step 1
of docs/experiments/2026-12-01-recap-setups-by-budget.md: every input completes, no cited timestamp is dropped
for matching no transcript line, the whole process's peak memory footprint (from OUT/<fix>.time) stays under 9 GB
(the owner's choice on 2026-12-02, over the MLX peak, which leaves out the process's other memory), and no input that completed under the baseline
loses more than 10% of its items. Passing fixes are listed simplest first (fewest fixes combined). The output
holds counts, times, memory and digests only, so it can be committed.
"""
import hashlib
import json
from pathlib import Path
import re
import sys

MEMORY_LIMIT_BYTES = 9 * 10**9
MAX_ITEM_LOSS = 0.10


def time_stats(path):
    if not path.is_file():
        return None
    text = path.read_text()
    real = re.search(r"([\d.]+) real", text)
    peak = re.search(r"(\d+)\s+peak memory footprint", text)
    return {"process_seconds": float(real.group(1)) if real else None,
            "peak_footprint_bytes": int(peak.group(1)) if peak else None}


def failure_kind(run):
    """Where a failed recap broke: cut off at the cap in an extract or the merge, or invalid JSON."""
    if run["status"] == "done":
        return None
    last = run["replies"][-1] if run["replies"] else None
    if last and last["reply_tokens"] >= run["max_tokens"]:
        return f"cut off at the cap in {last['kind']}"
    return "unreadable reply"


def entry(run, summary):
    return {"status": run["status"], "failure": failure_kind(run), "reason": run.get("reason"),
            "lines": run["lines"], "lines_sha256": run["lines_sha256"], "chunks": run["chunks"],
            "seconds": round(run["seconds"], 2), "mlx_peak_bytes": run["mlx_peak_bytes"],
            "items": run.get("items"), "evidence": run.get("evidence"),
            "reply_tokens": [r["reply_tokens"] for r in run["replies"]],
            "loops_stopped": run.get("loops_stopped", 0), "cut_at_cap": run.get("cut_at_cap", 0),
            "salvaged": run.get("salvaged", 0), "salvage_items_dropped": run.get("salvage_items_dropped", 0),
            "summary_sha256": hashlib.sha256(summary.read_bytes()).hexdigest() if summary.is_file() else None}


def judge(runs, baseline, process):
    """The rule's four parts for one fix's runs, given the baseline's runs and the fix's process stats."""
    done = [r for r in runs.values() if r["status"] == "done"]
    losses = {}
    for name, run in runs.items():
        before = baseline.get(name)
        if before and before["status"] == "done" and before["items"]:
            after = run["items"] if run["status"] == "done" else 0
            loss = (before["items"] - after) / before["items"]
            if loss > MAX_ITEM_LOSS:
                losses[name] = round(loss, 3)
    peak = max((r["mlx_peak_bytes"] for r in runs.values()), default=None)
    footprint = (process or {}).get("peak_footprint_bytes")
    rule = {
        "all_complete": len(done) == len(runs),
        "no_dropped_citations": all(r["evidence"]["evidence_dropped"] == 0 for r in done),
        "under_memory_limit": footprint is not None and footprint < MEMORY_LIMIT_BYTES,
        "no_item_loss_over_10_percent": not losses,
    }
    return {"completed": len(done), "inputs": len(runs), "mlx_peak_bytes": peak, "peak_footprint_bytes": footprint,
            "evidence_dropped": sum(r["evidence"]["evidence_dropped"] for r in done),
            "inputs_losing_items": losses, "rule": rule, "passes": all(rule.values()) and bool(runs)}


def main(out):
    out = Path(out)
    fixes = {}
    for run_path in sorted(out.glob("*/*/run.json")):
        run = json.loads(run_path.read_text(encoding="utf-8"))
        fixes.setdefault(run["fix"], {})[run["input"]] = entry(run, run_path.parent / "summary.md")
    inputs = sorted({name for runs in fixes.values() for name in runs})
    baseline = fixes.get("baseline", {})
    result = {"inputs": inputs, "fixes": {}}
    for fix, runs in sorted(fixes.items()):
        process = time_stats(out / f"{fix}.time")
        result["fixes"][fix] = {"process": process, "missing_inputs": sorted(set(inputs) - set(runs)),
                                **judge(runs, baseline, process), "runs": runs}
        if result["fixes"][fix]["missing_inputs"]:
            result["fixes"][fix]["passes"] = False
    passing = [f for f, r in result["fixes"].items() if r["passes"] and f != "baseline"]
    result["passing_simplest_first"] = sorted(passing, key=lambda f: (f.count("+"), f))
    json.dump(result, sys.stdout, indent=1)
    print()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: scores.py OUT")
    main(sys.argv[1])
