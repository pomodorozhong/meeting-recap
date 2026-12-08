"""Step 1 of the recap setup search: recap every input under one candidate fix for the cut-off and the loop.

Plan: docs/experiments/2026-12-01-recap-setups-by-budget.md (step 1). The recap model is Qwen3.5 9B, pinned as in
the pipeline, with thinking off and greedy decoding; only the fix changes between runs. --model picks one of the
other pinned candidates instead (still thinking off and greedy), to check a fix on them; give each model its own OUT.
Step 2 (step2.py) calls recap() with the other SETTINGS as well.

    uv run --project experiments/recap-setups experiments/recap-setups/run.py REAL AUDIO8 OUT --fix NAME [--model M]

REAL is the folder of the 16 saved real-call pipeline outputs (one <call>/ folder each, with turns.json,
speakers.json, lines.json, asr.json and diarization.json), kept outside the repository. AUDIO8 is the Audio8
reruns' output folder; the three english-audit cells where Turbo's recap looped (#115) are read from it. NAME is
"baseline" (today's recap) or one or more of FIXES joined by "+", in the order FIXES lists them.

For each input the script rebuilds the transcript lines from turns.json and speakers.json the way the pipeline does,
applies the fix's line changes, and writes OUT/<input>/<fix>/{lines.json,notes.json,summary.md,run.json}. Real
calls are named real-01, real-02, ... (never by their folder names, which may name the call), and
OUT/real-inputs.json records which folder each number is. With no
line change, the rebuilt lines must equal the ones the earlier recap read (a real call's lines.json from the 16-call
pass, a cell's .summary-input.json from the Audio8 reruns), so every fix starts from the same transcript. A fix whose run.json already exists for an input is skipped; --force reruns it,
--todo prints the inputs that would run, and --check-lines rebuilds every input's lines without loading the model.
run.sh runs each fix in its own process, so peak memory is measured per fix.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import lines as transcript

# Decision 28: the recap itself (prompts, fixes, settings, the model) is the pipeline's recap_model.py, shared rather
# than copied, so step 1 to 3 test the recap the pipeline runs.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "whisper-sortformer"))
from recap_model import *  # noqa: E402,F403  run.X names stay as step2.py and the tests use them

# The three cells of the Audio8 reruns where Turbo's two long english-audit lines made the recap loop (#115).
CELLS = {
    "audio8-pairs-turbo-sortformer": "pairs/english-audit/turbo-sortformer",
    "audio8-pairs-turbo-who": "pairs/english-audit/turbo-who",
    "audio8-collection-turbo-who": "collection/english-audit/fast",
}


# ---- inputs


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# The lines each kind of input's earlier recap read: the 16-call pass saved lines.json, and the pipeline keeps the
# summary stage's input as .summary-input.json.
SAVED_LINES = {"real": "lines.json", "audio8": ".summary-input.json"}


def find_inputs(real, audio8):
    """name -> (kind, folder) for every real call in REAL and the looped Audio8 cells in AUDIO8.

    A real call's folder name may name the call, so it is never used as the input's name: the calls are numbered
    real-01, real-02, ... in the order of their folder names, and OUT/real-inputs.json keeps which is which."""
    found = {}
    folders = sorted(p for p in Path(real).iterdir() if (p / "turns.json").is_file())
    for number, folder in enumerate(folders, 1):
        found[f"real-{number:02d}"] = ("real", folder)
    for name, relative in CELLS.items():
        found[name] = ("audio8", Path(audio8) / relative)
    for name, (kind, folder) in found.items():
        needed = ["turns.json", "speakers.json", "asr.json", "diarization.json", SAVED_LINES[kind]]
        missing = [f for f in needed if not (folder / f).is_file()]
        if missing:
            raise ValueError(f"{name}: no {', '.join(missing)} in its folder")
    if not any(kind == "real" for kind, _ in found.values()):
        raise ValueError(f"no real-call folders with turns.json in {real}")
    return found


def build_lines(kind, folder, fixes, convert):
    """The transcript lines the recap reads for one input under one fix."""
    turns = read_json(folder / "turns.json")
    if "segments" in fixes and not all("asr_segment" in t for t in turns):
        turns = transcript.attach(read_json(folder / "asr.json"), read_json(folder / "diarization.json"),
                                  keep_segments=True)
    labels = read_json(folder / "speakers.json")["labels"]
    missing = sorted({t["speaker_id"] for t in turns} - set(labels))
    if missing:
        raise ValueError(f"{folder.name}: speakers.json has no name for {', '.join(missing)}")
    named = transcript.named_turns(turns, labels, convert)
    if "split-lines" in fixes:
        named = transcript.split_long(named)
    result = transcript.transcript_lines(named)
    if not ({"segments", "split-lines"} & set(fixes)) and result != read_json(folder / SAVED_LINES[kind]):
        raise ValueError(f"{folder.name}: lines rebuilt from turns.json differ from its saved {SAVED_LINES[kind]}")
    return result


REAL_INPUTS = "real-inputs.json"


def check_real_inputs(out, found, write):
    """Keep OUT/real-inputs.json, which real call each real-NN is. Refuses a REAL whose calls differ from the ones
    OUT was started with, since the numbers would then point at other calls. Writes the file when `write` and absent."""
    names = {name: folder.name for name, (kind, folder) in found.items() if kind == "real"}
    path = out / REAL_INPUTS
    if path.is_file():
        saved = read_json(path)
        changed = sorted(n for n in set(names) | set(saved) if saved.get(n) != names.get(n))
        if changed:
            raise ValueError(f"REAL's calls differ from the ones {path} records ({', '.join(changed)}); "
                             "use the REAL that OUT was started with, or a new OUT")
    elif write:
        out.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(names, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def source_digests(folder):
    return {f: sha256((folder / f).read_bytes())
            for f in ("turns.json", "speakers.json", "asr.json", "diarization.json", *SAVED_LINES.values())
            if (folder / f).is_file()}


def check_model(out, name, write):
    """OUT holds one model's recaps: refuse another model, so run names never mix models. Recaps without a
    model.json are the default model's."""
    path = out / "model.json"
    saved = json.loads(path.read_text())["model"] if path.is_file() else None
    if saved is None and any(out.glob("*/*/run.json")):
        saved = DEFAULT_MODEL
    if saved is not None and saved != name:
        raise ValueError(f"OUT holds {saved}'s recaps; use another OUT for {name}")
    if saved is None and write and name != DEFAULT_MODEL:
        out.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"model": name}) + "\n")


def inside_git(path):
    return any((p / ".git").exists() for p in [path.resolve(), *path.resolve().parents])


def main(argv=None, model_class=Model, convert=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("real", type=Path, help="folder of the saved real-call pipeline outputs")
    parser.add_argument("audio8", type=Path, help="the Audio8 reruns' output folder")
    parser.add_argument("out", type=Path, help="a folder outside Git")
    parser.add_argument("--fix", default="baseline", help="baseline, or fixes joined by + from: " + ", ".join(FIXES))
    parser.add_argument("--model", default=DEFAULT_MODEL, choices=MODELS,
                        help="the recap model (default: the pipeline's); give each model its own OUT")
    parser.add_argument("--inputs", help="comma-separated input names to run (default: all)")
    parser.add_argument("--force", action="store_true", help="rerun inputs that already have a run.json")
    parser.add_argument("--todo", action="store_true", help="print the inputs this run would recap, then stop")
    parser.add_argument("--check-lines", action="store_true",
                        help="rebuild every input's lines under this fix and stop, without the model")
    args = parser.parse_args(argv)
    try:
        fixes = parse_fix(args.fix)
        found = find_inputs(args.real, args.audio8)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    all_found = found  # real-inputs.json records every real call, also when --inputs runs only some
    if args.inputs:
        unknown = sorted(set(args.inputs.split(",")) - set(found))
        if unknown:
            parser.error(f"unknown input {', '.join(unknown)}; inputs: {', '.join(found)}")
        found = {name: found[name] for name in args.inputs.split(",")}
    if inside_git(args.out):
        parser.error("OUT must be outside Git: the recaps quote private calls")
    if convert is None:
        from opencc import OpenCC

        convert = OpenCC("s2tw").convert

    if args.check_lines:
        for name, (kind, folder) in found.items():
            try:
                built = build_lines(kind, folder, fixes, convert)
            except ValueError as error:
                parser.error(str(error))
            same = not ({"segments", "split-lines"} & set(fixes))
            print(f"{name}: {len(built)} lines" + (f", matches {SAVED_LINES[kind]}" if same else ""))
        return

    try:
        check_model(args.out, args.model, write=not args.todo)
        check_real_inputs(args.out, all_found, write=not args.todo)
    except ValueError as error:
        parser.error(str(error))
    todo = [n for n in found if args.force or not (args.out / n / args.fix / "run.json").exists()]
    if args.todo:
        print("\n".join(todo))
        return
    prepared = {}
    for name in todo:
        kind, folder = found[name]
        try:
            prepared[name] = build_lines(kind, folder, fixes, convert)
        except ValueError as error:
            parser.error(str(error))
    model = model_class(args.model) if todo else None
    for name, (kind, folder) in found.items():
        if name not in todo:
            print(f"{name} {args.fix}: already done, skipping (--force reruns it)")
            continue
        lines = prepared[name]
        run_folder = args.out / name / args.fix
        run_folder.mkdir(parents=True, exist_ok=True)
        for stale in ("lines.json", "notes.json", "summary.md", "run.json"):  # an earlier run's files must not outlive it
            (run_folder / stale).unlink(missing_ok=True)
        data = json.dumps(lines, ensure_ascii=False, indent=1).encode() + b"\n"
        (run_folder / "lines.json").write_bytes(data)
        record, notes = recap(lines, model, fixes, args.model)
        record = {"input": name, "kind": kind, "fix": args.fix, "fixes": {f: FIXES[f] for f in fixes},
                  "sources": source_digests(folder), "lines_sha256": sha256(data), **record}
        if notes is not None:
            (run_folder / "notes.json").write_text(json.dumps(notes, ensure_ascii=False, indent=1) + "\n",
                                                   encoding="utf-8")
            (run_folder / "summary.md").write_text(summary_markdown(notes), encoding="utf-8")
        # run.json is written last, so its presence means the input finished (done or failed).
        (run_folder / "run.json").write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{name} {args.fix}: {record['status']}" + (f" ({record['reason']})" if "reason" in record else ""))


if __name__ == "__main__":
    sys.exit(main())
