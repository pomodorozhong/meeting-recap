"""Score how well Whisper understands each voice, turn by turn, in a set of generated collection calls.

Usage: uv run check_voice_turns.py FOLDER [--output REPORT.json] [--voice VOICE] [--context TURNS]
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
20分钟 for the script's 二十分鐘, 27,900 for 兩萬七千九 and 90% for 百分之九十), a number cut short is read in
full (六百二 is 六百二十, as Whisper's 620 is), 两 becomes 二 (下午2点 for 下午兩點), and the sentence-final particle
啰 and 喽 become one character (Whisper writes 哈喽 for the script's 哈囉, which OpenCC turns into 哈啰), as do
著 and 着 (OpenCC keeps the script's 留著, which Whisper writes 留着), 帐 and 账 (帐号 for 账号) and the words
泄漏 and 泄露. Punctuation is dropped, so a half-width comma is never an error. The
collection's own transcript scorer, score_transcripts.py, doesn't do this, so its error rates are not
comparable with these. With --voice VOICE, only the turns of the speakers the script gives that voice are decoded,
such as the one speaker a recast version voiced anew. With --context TURNS, Whisper is given the script's text of
up to that many turns before each one as its prompt (in Simplified characters for Mandarin), as a listener would
have heard them, so a short line like 九楼 isn't heard as 酒楼 for want of context; the turn's own text is never
given. The earlier turns often name the same English terms, so a prompted report's term counts are not
comparable with an unprompted one's. With --rescore REPORT, an existing report is scored again this way from the text
and decodes it holds, without Whisper.
"""
import argparse
import json
from pathlib import Path
import re

from check_voice import MODEL, REVISION
from collection import SCRIPT_PATHS
from score_transcripts import edit_distance, normalizers

TERM = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[.+#-][A-Za-z0-9]+)*")
DIGITS = "零一二三四五六七八九"
SAME_SPEECH = {"两": "二", "啰": "喽", "著": "着", "账": "帐"}  # applied after OpenCC, which turns 兩 into 两 and 囉 into 啰
SAME_WORDS = {"泄露": "泄漏"}
# A number cut short after its unit, as in 六百二 or 两万七千九, read in full: 六百二十, 两万七千九百.
SHORTENED = re.compile(r"(?<=[一二三四五六七八九十])([百千万])([一二三四五六七八九])(?![零一二三四五六七八九十百千万])")
NEXT_UNIT = {"百": "十", "千": "百", "万": "千"}


def chinese_number(digits, top=True):
    """Read a run of digits as Chinese numerals, the way the scripts write numbers: 20 is 二十, 105 is 一百零五,
    27900 is 二万七千九百. A leading 一十 is read 十 (15 is 十五), but not after 万 (10010 is 一万零一十)."""
    value = int(digits)
    if len(digits) > 8 or digits.startswith("0") and value:
        return "".join(DIGITS[int(d)] for d in digits)
    if value == 0:
        return "零"
    if value >= 10000:
        high, low = divmod(value, 10000)
        return chinese_number(str(high)) + "万" + ("零" if 0 < low < 1000 else "") + (chinese_number(str(low), False) if low else "")
    text, pending_zero = "", False
    for unit, size in (("千", 1000), ("百", 100), ("十", 10), ("", 1)):
        digit = value // size % 10
        if digit:
            text += ("零" if pending_zero and text else "") + DIGITS[digit] + unit
            pending_zero = False
        elif text:
            pending_zero = True
    return text[1:] if top and text.startswith("一十") else text


def zh_normalizer(normalize):
    """Wrap the shared Mandarin normalizer so the script's and Whisper's spellings of the same speech match."""
    def spell(text):
        text = re.sub(r"(\d+(?:\.\d+)?)[%％]", r"百分之\1", re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text))
        text = re.sub(r"(\d+)\.(\d+)", lambda m: chinese_number(m.group(1)) + "点" + "".join(DIGITS[int(d)] for d in m.group(2)),
                      text)
        characters = normalize(re.sub(r"\d+", lambda m: chinese_number(m.group()), text))
        text = "".join(SAME_SPEECH.get(character, character) for character in characters)
        for word, same in SAME_WORDS.items():
            text = text.replace(word, same)
        return list(SHORTENED.sub(lambda m: m.group(0) + NEXT_UNIT[m.group(1)], text))
    return spell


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


def check(folder, voice=None, context=0):
    import mlx_whisper
    from huggingface_hub import snapshot_download
    from opencc import OpenCC

    model = snapshot_download(repo_id=MODEL, revision=REVISION, allow_patterns=["config.json", "weights.npz"])
    normalize = scorers()
    simplify = OpenCC("t2s").convert
    turns = []
    for name, script_path in SCRIPT_PATHS.items():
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
            before = " ".join(earlier["text"] for earlier in script["turns"][max(0, number - 1 - context):number - 1])
            prompt = (simplify(before) if language == "zh" else before) or None
            decoded = mlx_whisper.transcribe(str(path), path_or_hf_repo=model, language=language, temperature=0.0,
                                             condition_on_previous_text=False, initial_prompt=prompt)["text"].strip()
            errors, units = score_turn(normalize, language, turn["text"], decoded)
            terms = english_terms(turn["text"]) if language == "zh" else []
            turns.append({"call": name, "turn": number, "voice": speakers[turn["speaker"]]["voice"],
                          "language": language, "text": turn["text"], "decoded": decoded,
                          "errors": errors, "units": units, "terms": [[term, heard(term, decoded)] for term in terms]})
        print(f"{name}: turns decoded", flush=True)
    return {"folder": str(folder), "model": {"repository": MODEL, "revision": REVISION},
            "settings": {"temperature": 0.0, "condition_on_previous_text": False, "language": "the script's",
                         "context_turns": context},
            **({"voice": voice} if voice else {}),
            "voices": summarize(turns), "turns": turns}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--output", type=Path, help="report path (default: FOLDER/voice-turns.json)")
    parser.add_argument("--voice", help="decode only the turns of the speakers with this script voice")
    parser.add_argument("--context", type=int, default=0, metavar="TURNS",
                        help="prompt Whisper with the script's text of up to this many turns before each one")
    parser.add_argument("--rescore", type=Path, metavar="REPORT", help="score an existing report again, in place")
    args = parser.parse_args()
    if bool(args.folder) == bool(args.rescore):
        parser.error("give a FOLDER to decode, or --rescore REPORT")
    if args.rescore:
        report = rescore(json.loads(args.rescore.read_text(encoding="utf-8")))
        output = args.rescore
    else:
        report = check(args.folder, args.voice, args.context)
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
