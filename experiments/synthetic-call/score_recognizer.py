"""Judge a new recognizer's run on the Audio8 collection against the recognizer-candidate rule (#112, #113).

Usage: uv run --locked --project experiments/synthetic-call python experiments/synthetic-call/score_recognizer.py
           FIXTURES COLLECTION RUN TRANSCRIPT_SCORES --output REPORT

FIXTURES is the verified Audio8 collection. COLLECTION is the `collection` folder of the Audio8 reruns
(docs/experiments/2026-11-30-audio8-collection-reruns.md), whose <call>/who.json and <call>/turbo.json are reused, so
the new recognizer is attached to the same Who segments as Turbo. RUN holds the new recognizer's <call>/asr.json, and
TRANSCRIPT_SCORES is score_transcripts.py's report on RUN. The report holds counts, rates and digests only.

The rule, fixed before any run (in each candidate's plan):
- error: pooled Mandarin CER at most 2.85% or pooled English WER at most 0.59%, 10% below Turbo's 3.17% and 0.66%;
- word times: every word has a start and an end, no word ends before it starts, and no word starts before the one
  before it;
- speakers: attached to Who's segments by the pipeline's own attach step, the delivered speaker agreement on the
  fourteen calls is no more than 1 point below Turbo's on the same segments;
- memory: peak memory under 9 GB.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess

from collection import SCRIPTS, digest, load
from score_speakers import score as score_speakers

HERE = Path(__file__).resolve().parent
PIPE = HERE.parent / "pipelines" / "whisper-sortformer"
TURBO = {"zh": 0.0317, "en": 0.0066}
MAXIMUM_RATE = {"zh": 0.0285, "en": 0.0059}
MAXIMUM_SPEAKER_DROP = 0.01
MEMORY_LIMIT_GB = 9.0
CJK = re.compile(r"[㐀-鿿]")


def attach(asr, segments):
    """Turns from the pipeline's own attach step, run in its own project."""
    command = "import json,sys,pipeline; print(json.dumps(pipeline.attach(*json.load(sys.stdin))))"
    return json.loads(subprocess.check_output([PIPE / ".venv/bin/python", "-c", command], cwd=PIPE,
                                              input=json.dumps([asr, segments]), text=True))


def delivered(source, asr, segments):
    scored = score_speakers(asr, segments, load(source / "manifest.json")["call_sha256"], attach(asr, segments),
                            source)
    return {k: scored["transcript"][k] for k in ("aligned", "agree")}


def word_times(asr):
    words = [w for s in asr["segments"] for w in s.get("words") or [] if w.get("word", "").strip()]
    timed = [w for w in words if isinstance(w.get("start"), (int, float)) and isinstance(w.get("end"), (int, float))]
    ends_first = sum(w["end"] < w["start"] for w in timed)
    back = sum(b["start"] < a["start"] for a, b in zip(timed, timed[1:]))
    return {"words": len(words), "untimed": len(words) - len(timed), "ends_before_start": ends_first,
            "starts_before_previous": back}


def chinese_form(text, to_simplified, to_traditional):
    """CJK characters that only Simplified or only Traditional Chinese writes this way."""
    chars = CJK.findall(text)
    return {"cjk_characters": len(chars),
            "simplified_only": sum(to_traditional(c) != c for c in chars),
            "traditional_only": sum(to_simplified(c) != c for c in chars)}


def rate(totals):
    return totals["agree"] / totals["aligned"] if totals["aligned"] else 0.0


def score(fixtures, collection, run, transcript_scores):
    from opencc import OpenCC

    to_simplified, to_traditional = OpenCC("t2s").convert, OpenCC("s2t").convert
    calls, speakers = {}, {"candidate": {"aligned": 0, "agree": 0}, "turbo": {"aligned": 0, "agree": 0}}
    times = {"words": 0, "untimed": 0, "ends_before_start": 0, "starts_before_previous": 0}
    peaks, seconds = [], 0.0
    for name in SCRIPTS:
        source, saved = fixtures / name, collection / name
        asr = load(run / name / "asr.json")
        if asr.get("audio_sha256", digest(source / "call.wav")) != digest(source / "call.wav"):
            raise ValueError(f"{name}: the run's audio is not this collection's call")
        segments = load(saved / "who.json")["segments"]
        row = {"word_times": word_times(asr), "asr_sha256": digest(run / name / "asr.json")}
        for key, value in row["word_times"].items():
            times[key] += value
        row["speakers"] = {"candidate": delivered(source, asr, segments),
                           "turbo": delivered(source, load(saved / "turbo.json"), segments)}
        for arm in speakers:
            for key in ("aligned", "agree"):
                speakers[arm][key] += row["speakers"][arm][key]
        if load(SCRIPTS[name]).get("language", "zh") == "zh":
            row["chinese_form"] = chinese_form(asr["text"], to_simplified, to_traditional)
        if asr.get("peak_memory_gb") is not None:
            peaks.append(asr["peak_memory_gb"])
        seconds += asr.get("elapsed_seconds") or 0.0
        calls[name] = row
    groups = load(transcript_scores)["groups"]
    rates = {language: groups[language]["rate"] for language in ("zh", "en")}
    speaker_rates = {arm: rate(totals) for arm, totals in speakers.items()}
    peak = max(peaks) if peaks else None
    rule = {
        "lower_error": any(rates[language] <= MAXIMUM_RATE[language] for language in rates),
        "word_times": times["words"] > 0 and not (times["untimed"] or times["ends_before_start"]
                                                  or times["starts_before_previous"]),
        "speakers": speaker_rates["candidate"] >= speaker_rates["turbo"] - MAXIMUM_SPEAKER_DROP,
        "memory": peak is not None and peak < MEMORY_LIMIT_GB,
    }
    form = {key: sum(row["chinese_form"][key] for row in calls.values() if "chinese_form" in row)
            for key in ("cjk_characters", "simplified_only", "traditional_only")}
    return {"error_rates": rates, "maximum_rates": MAXIMUM_RATE, "turbo_rates": TURBO,
            "word_times": times, "speakers": {**speakers, "rates": speaker_rates}, "chinese_form": form,
            "peak_memory_gb": peak, "decode_seconds": round(seconds, 2), "rule": rule,
            "passes": all(rule.values()), "transcript_scores_sha256": digest(transcript_scores), "calls": calls}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fixtures", type=Path, metavar="FIXTURES")
    parser.add_argument("collection", type=Path, metavar="COLLECTION")
    parser.add_argument("run", type=Path, metavar="RUN")
    parser.add_argument("transcript_scores", type=Path, metavar="TRANSCRIPT_SCORES")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = score(args.fixtures, args.collection, args.run, args.transcript_scores)
    args.output.write_text(json.dumps(report, indent=1) + "\n")
    print(f"zh CER {report['error_rates']['zh']:.2%}, en WER {report['error_rates']['en']:.2%}; speakers "
          f"{report['speakers']['rates']['candidate']:.2%} against Turbo's {report['speakers']['rates']['turbo']:.2%}; "
          f"peak {report['peak_memory_gb']} GB; " + ("passes" if report["passes"] else "fails: " + ", ".join(
              k for k, v in report["rule"].items() if not v)))


if __name__ == "__main__":
    main()
