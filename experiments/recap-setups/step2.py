"""Step 2 of the recap setup search: what step2.sh runs, and the recap of one pipeline transcript.

Plan: docs/experiments/2026-12-01-recap-setups-by-budget.md (step 2). step2.sh runs the pipeline's recognizer and
diarizer on each timed call, then every recap setting of a memory budget on one transcript per call, each in its own
process under /usr/bin/time -l; costs.py turns the saved outputs into the step's table.

    step2.py folder REAL CALL                 the folder of real call CALL (real-NN, numbered as in step 1)
    step2.py stages --budget GB               the "recognizer diarizer" pairs a budget's setups use, one per line
    step2.py recaps --budget GB               the "model setting" pairs a budget's setups use, one per line
    step2.py recap TRANSCRIPT RUN --model M --setting S
                                              recap a pipeline output folder into RUN with step 1's chosen fix
    step2.py survivors OUT --budget GB [--capped-asr DIR ...]
                                              the setups the check reruns on CHECK_CALL, one per line, with the
                                              recognizer peaks of capped reruns where given (see costs.py)

RUN gets lines.json, notes.json, summary.md and run.json (written last); a RUN with a run.json is skipped.
"""
import argparse
import json
from pathlib import Path
import sys

import lines as transcript
import run

# Plan change of 2026-12-03: the four saved calls of 50 to 58 minutes are timed, and their costs scaled to 60
# minutes; the setups that survive are rerun on the 79-minute call to check their peak memory past an hour.
CALLS = ("real-07", "real-08", "real-09", "real-16")
CHECK_CALL = "real-12"
FIX = "code-merge+loop-stop+split-retry+line-ids+salvage"  # step 1's chosen fix
BUDGETS = (5, 9)  # GB, whole process; the plan's two memory budgets
MINUTES = (5, 30)  # the plan's two time budgets, for a one-hour call
# What each memory budget's run covers: a stage whose measured peak is already over the budget is left out.
# Full Whisper (9.00 GB) and Qwen3-ASR 1.7B (8.16 GB) can't fit 5 GB.
# Plan change of 2026-12-06 (#136): Qwen3-ASR 0.6B (about 6 GB on its own) joins the 9 GB run, with Who only, since
# Sortformer alone takes about 23 minutes per hour and so can't reach the 5 minute cells.
RECOGNIZERS = {5: ("turbo-q4",), 9: ("turbo-q4", "large-v3", "qwen3-asr-0.6b")}
DIARIZERS = ("who", "sortformer")
DIARIZERS_OF = {"qwen3-asr-0.6b": ("who",)}


def diarizers(recognizer):
    return DIARIZERS_OF.get(recognizer, DIARIZERS)

# Gemma4 E2B's card gives no sampling. Plan change of 2026-12-06: Gemma4 takes the budget with its own tags (#135),
# and every model with sampling also takes it with the budget (#134).
SETTINGS = {
    "gemma4-e2b": ("off", "thinking", "budget"),
    "minicpm5-2b": ("off", "budget", "sampled", "sampled-budget"),
    "lfm3-1.7b": ("off", "budget", "sampled", "sampled-budget"),
    "spark-x2.6-4b": ("off", "budget", "sampled", "sampled-budget"),
    "qwen3.5-9b": ("off", "budget", "sampled", "sampled-budget"),
}
# Spark (5.21 GB) and Qwen3.5 9B (7.67 GB) went over 5 GB in step 1.
MODELS = {5: ("gemma4-e2b", "minicpm5-2b", "lfm3-1.7b"), 9: tuple(SETTINGS)}
# Plan change of 2026-12-03: the project owner keeps Gemma4 E2B in step 3 whatever its memory and dropped citations.
KEPT = ("gemma4-e2b",)


def transcript_name(recognizer, diarizer):
    return f"{recognizer}-{diarizer}"


def timed_transcript(budget):
    """The transcript every recap setting is timed on: the budget's first recognizer, with Who."""
    return transcript_name(RECOGNIZERS[budget][0], "who")


def recap_name(model, setting):
    return f"{model}@{setting}"


def setups(budget):
    """Every (recognizer, diarizer, model, setting) of a budget's run."""
    return [(r, d, m, s) for r in RECOGNIZERS[budget] for d in diarizers(r) for m in MODELS[budget]
            for s in SETTINGS[m]]


def call_folders(real):
    """real-NN -> folder, numbered in name order as step 1's run.py numbers them."""
    folders = sorted(p for p in Path(real).iterdir() if (p / "turns.json").is_file())
    return {f"real-{n:02d}": folder for n, folder in enumerate(folders, 1)}


def recap_transcript(folder, out, model_name, setting, model_class=run.Model, convert=None):
    """Recap a pipeline output folder (turns.json and speakers.json) into OUT, as run.py does for step 1."""
    folder, out = Path(folder), Path(out)
    if (out / "run.json").exists():
        print(f"{out}: already done, skipping")
        return None
    run.check_setting(model_name, setting)
    if convert is None:
        from opencc import OpenCC

        convert = OpenCC("s2tw").convert
    turns = run.read_json(folder / "turns.json")
    labels = run.read_json(folder / "speakers.json")["labels"]
    built = transcript.transcript_lines(transcript.named_turns(turns, labels, convert))
    if not built:
        raise ValueError(f"{folder}: the transcript is empty")
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("lines.json", "notes.json", "summary.md"):
        (out / stale).unlink(missing_ok=True)
    data = json.dumps(built, ensure_ascii=False, indent=1).encode() + b"\n"
    (out / "lines.json").write_bytes(data)
    fixes = run.parse_fix(FIX)
    record, notes = run.recap(built, model_class(model_name), fixes, model_name, setting)
    record = {"transcript": folder.name, "fix": FIX, "fixes": {f: run.FIXES[f] for f in fixes},
              "setting_description": run.SETTINGS[setting],
              "sources": {f: run.sha256((folder / f).read_bytes()) for f in ("turns.json", "speakers.json")},
              "lines_sha256": run.sha256(data), **record}
    if notes is not None:
        (out / "notes.json").write_text(json.dumps(notes, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (out / "summary.md").write_text(run.summary_markdown(notes), encoding="utf-8")
    (out / "run.json").write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{out}: {record['status']}" + (f" ({record['reason']})" if "reason" in record else ""))
    return record


def main(argv=None, model_class=run.Model, convert=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("folder")
    p.add_argument("real", type=Path)
    p.add_argument("call")
    for name in ("stages", "recaps"):
        commands.add_parser(name).add_argument("--budget", type=int, choices=BUDGETS, required=True)
    p = commands.add_parser("recap")
    p.add_argument("transcript", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--model", required=True, choices=SETTINGS)
    p.add_argument("--setting", required=True, choices=run.SETTINGS)
    p = commands.add_parser("survivors")
    p.add_argument("out", type=Path)
    p.add_argument("--budget", type=int, choices=BUDGETS, required=True)
    p.add_argument("--capped-asr", type=Path, action="append", default=[], metavar="DIR")
    args = parser.parse_args(argv)
    if args.command == "folder":
        folders = call_folders(args.real)
        if args.call not in folders:
            parser.error(f"no {args.call} in {args.real}: it holds {len(folders)} calls")
        print(folders[args.call])
    elif args.command == "stages":
        print("\n".join(f"{r} {d}" for r in RECOGNIZERS[args.budget] for d in diarizers(r)))
    elif args.command == "recaps":
        print("\n".join(f"{m} {s}" for m in MODELS[args.budget] for s in SETTINGS[m]))
    elif args.command == "recap":
        if run.inside_git(args.out):
            parser.error("RUN must be outside Git: the recaps quote private calls")
        try:
            recap_transcript(args.transcript, args.out, args.model, args.setting, model_class, convert)
        except (ValueError, OSError) as error:
            parser.error(str(error))
    else:
        import costs

        table = costs.table(args.out, args.budget, args.capped_asr)
        print("\n".join(" ".join(s["setup"]) for s in table["setups"] if s["survives"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
