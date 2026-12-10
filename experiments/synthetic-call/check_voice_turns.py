"""Score how well Whisper understands each voice, turn by turn, in a set of generated collection calls.

Usage: uv run check_voice_turns.py FOLDER [--output REPORT.json] [--voice VOICE]
FOLDER holds generated calls in the collection's layout (<call>/turns/NN-S.wav, manifest.json),
such as the collection itself or a re-voiced copy from generate_audio8.py. Every scripted turn is
decoded on its own with the English-word gate's Whisper model and settings, in the script's
language. Per voice it reports the English terms recovered in Mandarin turns (a term counts when
the decode holds it as a whole word, ignoring case and a space or hyphen inside it, so
"Time Out" is "timeout" and "multi stage" is "multi-stage"), the Mandarin character error rate and the English word error rate.
This term match is looser than the gate's, which needs the term exactly ("Time Out" fails there), so
these counts and the gate's verdict are not the same measure.

Before Mandarin is compared, both sides are put into one spelling where the script and Whisper write the
same speech differently, so that these don't count as errors: digits become Chinese numerals (Whisper writes
20分钟 for the script's 二十分鐘), 两 becomes 二 (下午2点 for 下午兩點), and the sentence-final particle
啰 and 喽 become one character (Whisper writes 哈喽 for the script's 哈囉, which OpenCC turns into 哈啰), as do
著 and 着 (OpenCC keeps the script's 留著, which Whisper writes 留着). The
collection's own transcript scorer, score_transcripts.py, doesn't do this, so its error rates are not
comparable with these. With --voice VOICE, only the turns of the speakers the script gives that voice are decoded,
such as the one speaker a recast version voiced anew. With --rescore REPORT, an existing report is scored again this way from the text
and decodes it holds, without Whisper.
"""
import argparse
import json
from pathlib import Path
import re

from check_voice import MODEL, REVISION
from collection import SCRIPTS
from score_transcripts import edit_distance, normalizers

TERM = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[.+#-][A-Za-z0-9]+)*")
DIGITS = "零一二三四五六七八九"
SAME_SPEECH = {"两": "二", "啰": "喽", "著": "着"}  # applied after OpenCC, which turns 兩 into 两 and 囉 into 啰


def chinese_number(digits):
    """Read a run of digits as Chinese numerals, the way the scripts write numbers: 20 is 二十, 105 is 一百零五."""
    value = int(digits)
    if len(digits) > 4 or digits.startswith("0") and value:
        return "".join(DIGITS[int(d)] for d in digits)
    if value == 0:
        return "零"
    text, pending_zero = "", False
    for unit, size in (("千", 1000), ("百", 100), ("十", 10), ("", 1)):
        digit = value // size % 10
        if digit:
            text += ("零" if pending_zero and text else "") + DIGITS[digit] + unit
            pending_zero = False
        elif text:
            pending_zero = True
    return text[1:] if text.startswith("一十") else text


def zh_normalizer(normalize):
    """Wrap the shared Mandarin normalizer so the script's and Whisper's spellings of the same speech match."""
    return lambda text: [SAME_SPEECH.get(character, character)
                         for character in normalize(re.sub(r"\d+", lambda m: chinese_number(m.group()), text))]


def score_turn(normalize, language, text, decoded):
    """Character or word errors and reference length of one decoded turn."""
    reference = normalize[language](text)
    return edit_distance(reference, normalize[language](decoded)), len(reference)


def scorers():
    normalize = normalizers()
    return {**normalize, "zh": zh_normalizer(normalize["zh"])}


def rescore(report):
    """Score an existing report's turns again from their text and decodes."""
    normalize = scorers()
    for turn in report["turns"]:
        turn["errors"], turn["units"] = score_turn(normalize, turn["language"], turn["text"], turn["decoded"])
    report["voices"] = summarize(report["turns"])
    return report


def english_terms(text):
    """The Latin-letter terms in a Mandarin line."""
    return TERM.findall(text)


def heard(term, decoded):
    """Whether the decode holds the term as a whole word, ignoring case and a space or hyphen inside it."""
    letters = [re.escape(c) for c in term.lower() if c not in " -"]
    pattern = r"(?<![a-z0-9])" + r"[\s-]?".join(letters) + r"(?![a-z0-9])"
    return bool(re.search(pattern, decoded.lower()))


def summarize(turns):
    """Add up per-turn results into per-voice rates and term counts."""
    voices = {}
    for turn in turns:
        voice = voices.setdefault(turn["voice"], {"zh_errors": 0, "zh_units": 0, "en_errors": 0,
                                                  "en_units": 0, "terms": 0, "terms_heard": 0})
        voice[f"{turn['language']}_errors"] += turn["errors"]
        voice[f"{turn['language']}_units"] += turn["units"]
        voice["terms"] += len(turn["terms"])
        voice["terms_heard"] += sum(found for _, found in turn["terms"])
    for voice in voices.values():
        voice["zh_cer"] = voice["zh_errors"] / voice["zh_units"] if voice["zh_units"] else None
        voice["en_wer"] = voice["en_errors"] / voice["en_units"] if voice["en_units"] else None
    return voices


def check(folder, voice=None):
    import mlx_whisper
    from huggingface_hub import snapshot_download

    model = snapshot_download(repo_id=MODEL, revision=REVISION, allow_patterns=["config.json", "weights.npz"])
    normalize = scorers()
    turns = []
    for name, script_path in SCRIPTS.items():
        if not (folder / name / "manifest.json").is_file():
            continue
        script = json.loads(script_path.read_text(encoding="utf-8"))
        language = script.get("language", "zh")
        # A re-voiced call may give its speakers other voices than the script does, as in a seed audition.
        speakers = json.loads((folder / name / "manifest.json").read_text(encoding="utf-8")).get(
            "speakers", script["speakers"])
        for number, turn in enumerate(script["turns"], 1):
            if voice and speakers[turn["speaker"]]["voice"] != voice:
                continue
            path = folder / name / "turns" / f"{number:02d}-{turn['speaker']}.wav"
            decoded = mlx_whisper.transcribe(str(path), path_or_hf_repo=model, language=language,
                                             temperature=0.0, condition_on_previous_text=False)["text"].strip()
            errors, units = score_turn(normalize, language, turn["text"], decoded)
            terms = english_terms(turn["text"]) if language == "zh" else []
            turns.append({"call": name, "turn": number, "voice": speakers[turn["speaker"]]["voice"],
                          "language": language, "text": turn["text"], "decoded": decoded,
                          "errors": errors, "units": units, "terms": [[term, heard(term, decoded)] for term in terms]})
        print(f"{name}: turns decoded", flush=True)
    return {"folder": str(folder), "model": {"repository": MODEL, "revision": REVISION},
            "settings": {"temperature": 0.0, "condition_on_previous_text": False, "language": "the script's"},
            **({"voice": voice} if voice else {}),
            "voices": summarize(turns), "turns": turns}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--output", type=Path, help="report path (default: FOLDER/voice-turns.json)")
    parser.add_argument("--voice", help="decode only the turns of the speakers with this script voice")
    parser.add_argument("--rescore", type=Path, metavar="REPORT", help="score an existing report again, in place")
    args = parser.parse_args()
    if bool(args.folder) == bool(args.rescore):
        parser.error("give a FOLDER to decode, or --rescore REPORT")
    if args.rescore:
        report = rescore(json.loads(args.rescore.read_text(encoding="utf-8")))
        output = args.rescore
    else:
        report = check(args.folder, args.voice)
        if args.voice and not report["turns"]:
            parser.error(f"no speaker in {args.folder}'s calls has the voice {args.voice}")
        output = args.output or args.folder / "voice-turns.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for voice, result in sorted(report["voices"].items()):
        cer = "" if result["zh_cer"] is None else f" Mandarin CER {result['zh_cer']:.1%}"
        wer = "" if result["en_wer"] is None else f" English WER {result['en_wer']:.1%}"
        print(f"{voice}: terms {result['terms_heard']}/{result['terms']}{cer}{wer}")
    print(f"report: {output}")


if __name__ == "__main__":
    main()
