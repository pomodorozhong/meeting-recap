"""Build a local web page that plays the same collection calls in several voice versions side by side.

Usage: uv run compare_voices.py OUT LABEL=FOLDER [LABEL=FOLDER ...] [--only-voice VOICE] [--turns LABEL=REPORT ...]
Each FOLDER holds generated calls in the collection's layout (OUT/<call>/call.wav, turns/,
transcript.json), as written by generate.py, generate_lfm3.py or generate_audio8.py. Put the
current collection first: it is the version the others are heard against. OUT gets index.html,
data.js and one link per version, and needs only a static file server, for example
`python3 -m http.server 5207 --bind 127.0.0.1 --directory OUT`. The audio is linked, not copied.
With --only-voice, the page keeps only the calls where that voice speaks (as the first version that has the
call names it, such as f5-news-female in the current collection) and only that voice's turns.
Each version's turn report from check_voice_turns.py (FOLDER/voice-turns.json, or the REPORT given with
--turns, for a folder that should only be read) marks the Mandarin turns Whisper decoded with errors, with
the error count, what it heard, and any English term it missed. Each line shows the exact text given to
Audio8 for the versions it made (from their manifests' text form), not the script's text; when versions were
given different text, each is shown with the versions it went to.
With --per-script, it also totals each version's Mandarin errors per call over the turns on the page, picks the
lowest among the versions after the first (the current collection, kept as the baseline) that passed the
English-word gate on handoff, lists ties, and prints the table and writes it to OUT/per-script.json. Ties are
left for a listener to break. With --no-baseline, every version is a candidate, for calls the current collection
doesn't have (such as the new collection's scripts in scripts-v2/).
"""
import argparse
import json
from pathlib import Path
import re
import shutil

from check_voice import TERMS, TURN_INDICES
from generate_audio8 import spoken_text_of

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "compare_voices.html"
LABEL = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


def parse_versions(pairs):
    """Turn LABEL=FOLDER arguments into an ordered {label: folder} map."""
    versions = {}
    for pair in pairs:
        label, separator, folder = pair.partition("=")
        if not separator or not folder:
            raise ValueError(f"expected LABEL=FOLDER, got {pair!r}")
        if not LABEL.match(label) or label in versions:
            raise ValueError(f"labels must be unique lowercase words with digits or dashes: {label!r}")
        path = Path(folder).expanduser().resolve()
        if not path.is_dir():
            raise ValueError(f"not a folder: {folder}")
        versions[label] = path
    if len(versions) < 2:
        raise ValueError("give at least two versions to compare")
    return versions


def gate_turns(name):
    """Mark the turns the English-word gate checks, so a listener can find them."""
    if name != "handoff":
        return {}
    return {TURN_INDICES[index] + 1: f"gate: “{term}”" for term, index in TERMS.items()}


def voiced_from_script(call):
    """Read a call's manifest if a script was voiced into it, or None for derived recordings."""
    path = call / "manifest.json"
    if not (call / "transcript.json").is_file() or not path.is_file():
        return None
    manifest = json.loads(path.read_text(encoding="utf-8"))
    return manifest if "speakers" in manifest else None


def load_turn_reports(versions, given):
    """Read each version's check_voice_turns.py report into {label: {(call, turn): result}}."""
    reports = {}
    for label, folder in versions.items():
        path = given.get(label) or folder / "voice-turns.json"
        if path.is_file():
            turns = json.loads(path.read_text(encoding="utf-8"))["turns"]
            reports[label] = {(turn["call"], turn["turn"]): turn for turn in turns}
    return reports


def scores(reports, name, number):
    """A turn's Mandarin errors per version: count, what Whisper heard and the terms it missed."""
    found = {}
    for label, turns in reports.items():
        turn = turns.get((name, number))
        if turn and turn["language"] == "zh":
            found[label] = {"errors": turn["errors"], "heard": turn["decoded"],
                            "missed": [term for term, heard in turn["terms"] if not heard]}
    return found


def collect(versions, only_voice=None, reports=None):
    """List every voiced call any version has, with its turns and which versions hold each file.

    Calls that no version voiced from a script, such as the collection's silence, channel and
    overlap recordings, have no turns to compare and are left out.
    """
    names = sorted({call.parent.name for folder in versions.values() for call in folder.glob("*/call.wav")})
    calls = []
    for name in names:
        have = [label for label, folder in versions.items() if (folder / name / "call.wav").is_file()]
        source = next((versions[label] / name for label in have if voiced_from_script(versions[label] / name)), None)
        if source is None:
            continue
        segments = json.loads((source / "transcript.json").read_text(encoding="utf-8"))["segments"]
        manifest = voiced_from_script(source)
        voices = {speaker: value["voice"] for speaker, value in manifest["speakers"].items()}
        if only_voice and only_voice not in voices.values():
            continue
        marks = gate_turns(name)
        speakers_of = {label: spoken_text_of(json.loads((versions[label] / name / "manifest.json").read_text(
            encoding="utf-8"))) for label in have if (versions[label] / name / "manifest.json").is_file()}
        speakers_of = {label: speak for label, speak in speakers_of.items() if speak}
        turns = []
        for number, segment in enumerate(segments, 1):
            if only_voice and voices[segment["speaker"]] != only_voice:
                continue
            file = f"turns/{number:02d}-{segment['speaker']}.wav"
            sent = {}
            for label, speak in speakers_of.items():
                sent.setdefault(speak(segment["text"]), []).append(label)
            turns.append({"n": number, "speaker": segment["speaker"], "text": segment["text"], "file": file,
                          "sent": [{"text": text, "versions": labels} for text, labels in sent.items()],
                          "have": [label for label in have if (versions[label] / name / file).is_file()],
                          "mark": marks.get(number, ""), "scores": scores(reports or {}, name, number)})
        durations = {}
        for label in have:
            path = versions[label] / name / "manifest.json"
            if path.is_file():
                durations[label] = json.loads(path.read_text(encoding="utf-8")).get("duration_seconds")
        calls.append({"name": name, "language": manifest.get("language", "zh"), "versions": have,
                      "seconds": durations,
                      "speakers": voices,
                      "turns": turns})
    return calls


def build(out, versions, only_voice=None, reports=None):
    """Write the page, its data and one link per version into OUT, replacing an earlier build."""
    calls = collect(versions, only_voice, reports)
    if not calls:
        raise ValueError("no call.wav found in any version")
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_symlink():
            old.unlink()
        elif old.name in ("index.html", "data.js"):
            old.unlink()
    for label, folder in versions.items():
        (out / label).symlink_to(folder, target_is_directory=True)
    data = {"versions": list(versions), "calls": calls}
    (out / "data.js").write_text("window.COMPARISON = " + json.dumps(data, ensure_ascii=False) + ";\n",
                                 encoding="utf-8")
    shutil.copyfile(TEMPLATE, out / "index.html")
    return calls


def gate_passed(folder):
    """Whether a version passed the English-word gate on handoff, or None if it has no gate report."""
    path = folder / "handoff" / "voice-check.json"
    return json.loads(path.read_text(encoding="utf-8"))["passed"] if path.is_file() else None


def per_script(calls, versions, baseline=True):
    """Each call's Mandarin errors per version, and the lowest among the gate-passing versions after the first.

    With baseline False, the first version is a candidate too.
    """
    candidates = list(versions)
    baseline = candidates.pop(0) if baseline else None
    gates = {label: gate_passed(folder) for label, folder in versions.items()}
    pool = [label for label in candidates if gates[label] is not False]
    rows = {}
    for call in calls:
        errors = {label: sum(turn["scores"][label]["errors"] for turn in call["turns"] if label in turn["scores"])
                  for label in versions if any(label in turn["scores"] for turn in call["turns"])}
        scored = [label for label in pool if label in errors]
        low = min((errors[label] for label in scored), default=None)
        rows[call["name"]] = {"errors": errors, "lowest": [label for label in scored if errors[label] == low]}
    return {"baseline": baseline, "pool": pool,
            "excluded": {label: "failed the English-word gate on handoff" for label in candidates if gates[label] is False},
            "calls": rows}


def print_per_script(table, versions):
    width = max(len(label) for label in versions) + 2
    print("call".ljust(12) + "".join(label.rjust(width) for label in versions) + "   lowest")
    for name, row in table["calls"].items():
        lowest = row["lowest"]
        verdict = lowest[0] if len(lowest) == 1 else "tie: " + ", ".join(lowest) if lowest else "-"
        print(name.ljust(12) + "".join(str(row["errors"].get(label, "-")).rjust(width) for label in versions)
              + "   " + verdict)
    for label, why in table["excluded"].items():
        print(f"({label} left out: {why})")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="folder to write the page into")
    parser.add_argument("versions", nargs="+", metavar="LABEL=FOLDER",
                        help="each voice version; the first is the current collection, unless --no-baseline")
    parser.add_argument("--only-voice", metavar="VOICE",
                        help="keep only the calls and turns of this voice, such as f5-news-female")
    parser.add_argument("--per-script", action="store_true",
                        help="total each version's Mandarin errors per call and write OUT/per-script.json")
    parser.add_argument("--no-baseline", action="store_true",
                        help="with --per-script, make the first version a candidate instead of the baseline")
    parser.add_argument("--turns", action="append", default=[], metavar="LABEL=REPORT",
                        help="a version's check_voice_turns.py report, if not FOLDER/voice-turns.json")
    args = parser.parse_args()
    if args.no_baseline and not args.per_script:
        parser.error("--no-baseline only matters with --per-script")
    try:
        versions = parse_versions(args.versions)
        given = {label: Path(path) for label, path in (pair.split("=", 1) for pair in args.turns)}
        if set(given) - set(versions):
            raise ValueError(f"--turns names unknown versions: {sorted(set(given) - set(versions))}")
        calls = build(args.out, versions, args.only_voice, load_turn_reports(versions, given))
    except ValueError as error:
        parser.error(str(error))
    missing = [f"{call['name']} (no {', '.join(label for label in versions if label not in call['versions'])})"
               for call in calls if len(call["versions"]) < len(versions)]
    print(f"{len(calls)} calls in {args.out}/index.html")
    if args.per_script:
        table = per_script(calls, versions, baseline=not args.no_baseline)
        (args.out / "per-script.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n",
                                                  encoding="utf-8")
        print_per_script(table, versions)
    if missing:
        print("missing in some versions: " + "; ".join(missing))


if __name__ == "__main__":
    main()
