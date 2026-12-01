"""Run the remaining registered comparisons after collection_decode.sh (all inference serial).

A phase can be rerun on a folder it stopped in: each unit (a model on a call or a span, a recap cell, a call's
turn evaluation) whose final output exists is kept, and an unfinished one is redone from the start, replacing the
log, timing and partial files a failed attempt left. A unit's final output is written only once the unit succeeded.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import numpy as np
import soundfile as sf

from collection import CONTROLS, HERE, RATE, SCRIPTS, build, digest, load

ROOT = HERE.parent.parent
PIPE = HERE.parent / "pipelines/whisper-sortformer"
MLX = HERE.parent / "mlx"
DIAR = HERE.parent / "diarization"
MODELS = {"whisper": ("mlx-community/whisper-large-v3-mlx", "49e6aa286ad60c14352c404340ded53710378a11"),
          "breeze": ("eoleedi/Breeze-ASR-25-mlx", "172151e3fd93ab6dc841d639f23dd48b24bc8301"),
          "turbo": ("mlx-community/whisper-large-v3-turbo-q4", "660c343bbf4e52ac257f0b7d952e5388e6f93bef")}
ALT_DIGESTS = {"ls-eend": "d375290fbaf031b22ee72cd4539f781bbf0c58add15fc64c457c3be89610ba04",
               "speaker-diarization": "94e171fd88406ba786232eb86860767185a57b47d89bda6dc8dd8b914563dafb"}


def save(path, obj):
    with path.open("x") as handle:
        json.dump(obj, handle, ensure_ascii=False, allow_nan=False)


def keep(path, obj):
    """Write obj to path, or check that a rerun computed what an earlier attempt wrote there."""
    if path.exists():
        if load(path) != json.loads(json.dumps(obj)):
            raise ValueError(f"{path} differs from what this run computed; use a new results folder")
        return
    save(path, obj)


def timed(out, name, command, done=None):
    """Run command with its output in OUT/NAME.log and /usr/bin/time's in NAME.time; skip it if `done` exists."""
    if done is not None and done.exists():
        print(out.name, name, "kept", flush=True)
        return
    print(out.name, name, flush=True)
    with (out / (name + ".log")).open("w") as log:  # replaces a failed attempt's log
        subprocess.run(["/usr/bin/time", "-l", "-o", out / (name + ".time"), *command], check=True,
                       stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "HF_HUB_OFFLINE": "1"})


def chunks(pcm, rate=RATE):
    """Return half-open sample spans. Keep 250 ms of context bordering each long zero run."""
    active = np.flatnonzero(pcm)
    if not active.size:
        return []
    minimum = 5 * rate
    groups = np.split(active, np.flatnonzero(np.diff(active) > minimum) + 1)
    spans = []
    for group in groups:
        first, last = int(group[0]), int(group[-1] + 1)
        start = 0 if first < minimum else first - rate // 4
        end = len(pcm) if len(pcm) - last < minimum else last + rate // 4
        spans.append((start, end))
    return spans


def split(source, case, lang):
    pcm, rate = sf.read(source / "call.wav", dtype="int16")
    if rate != RATE or pcm.ndim != 1:
        raise ValueError("unexpected audio format")
    spans = chunks(pcm)
    out = case / "split"
    out.mkdir(exist_ok=True)
    keep(out / "spans.json", spans)
    if spans == [(0, len(pcm))]:
        return
    for n, (start, end) in enumerate(spans):
        sf.write(out / f"{n}.wav", pcm[start:end].astype("float32") / 32768, RATE, subtype="FLOAT")
    for model, (repo, revision) in MODELS.items():
        if (out / f"{model}.json").exists():
            print(case.name, "split", model, "kept", flush=True)
            continue
        parts = []
        for n, (start, _) in enumerate(spans):
            target = out / f"{model}-{n}.json"  # run.py writes it only after transcribing
            timed(out, f"{model}-{n}", [MLX / ".venv/bin/python", MLX / "run.py", out / f"{n}.wav",
                                        target, repo, lang, "--revision", revision], target)
            part = load(target)
            for seg in part["segments"]:
                for item in [seg, *seg["words"]]:
                    item["start"] += start / rate
                    item["end"] += start / rate
            parts.append(part)
        save(out / f"{model}.json", {"text": " ".join(p["text"].strip() for p in parts),
                                      "segments": [s for p in parts for s in p["segments"]]})


def weights():
    # Ask the pipeline to verify its own cache using its locked environment.
    cmd = ('import json, pins; print(json.dumps({**{k:pins.check_weights(k) for k in ("sortformer","who")},'
           '**{k:pins.tree_sha256(pins.SORTFORMER_MODELS.parent / k) for k in ("ls-eend","speaker-diarization")}}))')
    data = json.loads(subprocess.check_output([PIPE / ".venv/bin/python", "-c", cmd], cwd=PIPE))
    if any(data[k] != v for k, v in ALT_DIGESTS.items()):
        raise ValueError("alternative diarizer weights differ from the historical benchmark")
    return data


def diarize(case, verified):
    keep(case / "weights.json", verified)
    wav = case / "audio.wav"
    fluid = PIPE / ".build/release/fluidaudiocli"
    who = PIPE / ".build/release/who-diarize"
    who_models = os.environ.get("WHO_MODELS") or Path.home() / "Library/Application Support/meeting-recap/who"
    timed(case, "who", [who, wav, case / "who.json", who_models], case / "who.json")
    convert = [sys.executable, DIAR / "sortformer_to_segments.py"]

    def converted(name, command):  # the converted segments are written last, so they mark the unit done
        if (case / f"{name}.json").exists():
            print(case.name, name, "kept", flush=True)
            return
        timed(case, name, [*command, "--output", case / f"{name}.raw.json"])
        subprocess.run([*convert, case / f"{name}.raw.json", case / f"{name}.json"], check=True)

    converted("sortformer", [fluid, "sortformer", wav])
    if case.name not in ("onboarding", "english-committee", "english-tabletop"):
        return
    for name, options in (("community", []), ("community-count", ["num=3" if case.name == "english-committee" else "num=4"])):
        timed(case, name, [DIAR / ".build/release/diarexp", wav, case / f"{name}.json", *options],
              case / f"{name}.json")
    for variant in ("dihard3", "ami", "callhome", "dihard2"):
        converted(f"lseend-{variant}", [fluid, "lseend", wav, "--variant", variant])


ABSOLUTE = re.compile(r"(?<![\w.~-])/[^\s\"'<>:,;()\[\]]+")


def without_local_paths(text):
    """TEXT with each absolute path made relative to the checkout, or `<outside repo>` when it is outside (#120).

    A failure reason quotes the pipeline's log, whose tracebacks name files by absolute path, and so the user's
    home folder; reasons are copied into results files that get committed.
    """
    roots = {str(ROOT), os.path.realpath(ROOT)}

    def relative(match):
        path = match.group()
        for root in roots:
            if path == root:
                return "."
            if path.startswith(root + "/"):
                return path[len(root) + 1:]
        return "<outside repo>"
    return ABSOLUTE.sub(relative, text)


def failed_reason(folder):
    """The error the pipeline recorded for its failed stage, or None."""
    try:
        stages = load(folder / "stages.json")
    except FileNotFoundError:
        return None
    return next((without_local_paths(f"{name}: {v['error']}") for name, v in stages.items()
                 if v.get("status") == "failed"), None)


def unreadable_recap(folder):
    """Why the recap model's reply couldn't be read, or None if the run failed for any other reason.

    Only the summary stage's failure counts, and only with a sign that a reply was unreadable: `summary_stage.py`
    records `failed` in `.summary.partial.json` when an extract or merge reply doesn't parse, and `recap.py` records
    the parse error itself when the final reply doesn't. A missing model, a crash or an empty transcript is not one.
    The reason names no absolute path (`without_local_paths`).
    """
    try:
        stage = load(folder / "stages.json").get("summary", {})
    except FileNotFoundError:
        return None
    if stage.get("status") != "failed":
        return None
    partial = folder / ".summary.partial.json"
    if partial.exists() and load(partial).get("failed"):
        return without_local_paths(f"summary: {load(partial)['failed']}")
    error = stage.get("error", "")
    if "summary model returned" in error or error.startswith("JSONDecodeError"):
        return without_local_paths(f"summary: {error}")
    return None


def recap(case, arm, command, prepare=None):
    """Run one recap cell. A cell whose summary exists, or whose failure is recorded, is kept as it is.

    A cell whose recap model gave an unreadable reply is a result, not a crash (2026-11-30 plan change): its folder
    stays as the pipeline left it, including `.summary.partial.json` with the model's raw replies, and
    `<arm>.failed.json` records why. The scorer counts it as a failed recap that scores zero on its call. Any other
    failure, such as speech recognition crashing or a missing model, stops the run so it isn't scored as a recap.
    """
    folder, marker = case / arm, case / (arm + ".failed.json")
    if (folder / "summary.json").exists() or marker.exists():
        print(case.name, arm, "kept", flush=True)
        return
    if folder.exists():  # left by an attempt that stopped on another failure; redo the cell from the start
        print(case.name, arm, "redone: removing the unfinished attempt", flush=True)
        shutil.rmtree(folder)
    if prepare:
        prepare()
    try:
        timed(case, arm, command)
    except subprocess.CalledProcessError as error:
        reason = unreadable_recap(folder)
        if reason is None:
            print(case.name, arm, "failed, not on an unreadable reply:", failed_reason(folder), flush=True)
            raise
        replies = folder / ".summary.partial.json"
        save(marker, {"returncode": error.returncode, "reason": reason,
                      "replies": replies.name if replies.exists() else None})
        print(case.name, arm, "failed; recorded in", marker.name, flush=True)


def recaps(source, case, lang):
    command = [PIPE / ".venv/bin/python", PIPE / "recap.py"]
    recap(case, "pipeline", [*command, "run", source / "call.wav", case / "pipeline", "--language", lang,
                                 "--diarizer", "sortformer"])
    if case.name == "silence":
        return
    exact = case / "exact"

    def turns():
        exact.mkdir()
        turns = [{"speaker_id": t["speaker"], "start_seconds": t["start"], "end_seconds": t["end"], "text": t["text"]}
                 for t in load(source / "transcript.json")["segments"]]
        save(exact / "turns.json", turns)
        save(exact / "speakers.json", {"labels": {t["speaker_id"]: "Speaker " + t["speaker_id"] for t in turns}})

    recap(case, "exact", [*command, "summarize", exact], turns)
    recap(case, "fast", [*command, "run", source / "call.wav", case / "fast",
                         "--language", lang, "--asr", "turbo-q4", "--diarizer", "who"])


def run(fixtures, root, phase, cases=None):
    if any((p / ".git").exists() for p in [root, *root.parents]):
        raise ValueError("results must be outside Git")
    build(fixtures, check_only=True)
    verified = weights() if phase == "diarize" else None
    for name in cases or (*SCRIPTS, *CONTROLS):
        source, case = fixtures / name, root / name
        if digest(source / "call.wav") != (case / "input.sha256").read_text().strip():
            raise ValueError(f"wrong input for {name}")
        lang = load(source / "manifest.json").get("language", "zh")
        if phase == "diarize":
            diarize(case, verified)
        elif phase == "split":
            split(source, case, lang)
        elif phase == "recaps" and name in ("onboarding", "english-audit", "silence"):
            recaps(source, case, lang)
        elif phase == "turns" and name != "silence":
            turn_order(source, case)


def turn_order(source, case):
    """Evaluate one call's turns; the report is moved into place only once the evaluation succeeded."""
    report, partial, review = case / "turn-order.json", case / "turn-order.json.partial", case / "review"
    if report.exists():
        print(case.name, "turns kept", flush=True)
        return
    if review.exists():  # left by an attempt that failed; the evaluation needs a new dataset folder
        shutil.rmtree(review)
    with partial.open("w") as handle:
        subprocess.run([sys.executable, HERE / "collection_turn_order.py", source, case, review],
                       stdout=handle, check=True)
    partial.rename(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("phase", choices=("diarize", "recaps", "split", "turns"))
    parser.add_argument("--case", choices=(*SCRIPTS, *CONTROLS), action="append",
                        help="run only this case (repeatable); finished results are never replaced")
    args = parser.parse_args()
    run(args.fixtures.resolve(), args.results.resolve(), args.phase, args.case)
