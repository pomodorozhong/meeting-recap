"""Speak the v2 F5 lines Audio8 got wrong in four text forms, and count how often Whisper hears the word it got wrong.

Usage: uv run audio8_boundary_check.py OUT REFERENCES
REFERENCES is a references/ folder of generate_audio8.py (such as a voice-options run's out/base/references), only
read. The lines are F5's in the new scripts where the owner heard every candidate voice say one word wrong: three
right after an English word (Mia 考了, sprint 原本, dark mode 移到) and one that isn't (帐号, heard as 账告). Each
is spoken by the three F5 candidates (vivian, serena, serena-phone) with the line's own turn seed and the next two,
in each text form:

  as written       the collection's text form: Simplified, 著 as 着, a space after full-width punctuation before English
  no spaces        as written, with no space between an English word and Chinese on either side
  half-width       as written, with ，。、：；？！ as half-width punctuation and a space after it
  comma after      as written, with a full-width comma between the wrong word and the English word right before it

A form that gives a line the same text as another (the 帐号 line has no English word) is left out for that line.

Each clip is decoded alone with the English-word gate's Whisper model and settings twice: with no prompt, and
prompted with the script's text of the two turns before it, as check_voice_turns.py --context 2 does; both are
scored with its Mandarin spellings.
OUT gets one WAV per clip and boundary-check.json with every decode; a clip already in OUT is decoded again but not
spoken again, so a stopped run resumes.
"""
import argparse
import json
from pathlib import Path
import re

from check_voice import MODEL, REVISION
from check_voice_turns import score_turn, scorers
from collection import SCRIPT_PATHS
from generate import RATE, level
from generate_audio8 import provenance, spoken_text

LINES = {("zh-hiring", 3): "考了", ("zh-sprint", 2): "原本", ("zh-sprint", 4): "移到", ("zh-vendor", 20): "帐号"}
VOICES = {"vivian": "vivian-zh", "serena": "serena-zh", "serena-phone": "serena-zh-phone-call"}
SEEDS = 3
SCRIPT_SEED = 7
CJK = r"[一-鿿]"
HALF_WIDTH = {"，": ",", "。": ".", "、": ",", "：": ":", "；": ";", "？": "?", "！": "!"}
VARIANTS = {
    "as written": lambda text, target: text,
    "no spaces": lambda text, target: re.sub(rf"(?<={CJK}) +(?=[A-Za-z])|(?<=[A-Za-z]) +(?={CJK})", "",
                                     re.sub(r"(?<=[，。！？、；：]) +(?=[A-Za-z])", "", text)),
    "half-width": lambda text, target: re.sub(r"[，。、：；？！] ?", lambda m: HALF_WIDTH[m.group()[0]] + " ", text).rstrip(),
    "comma after": lambda text, target: re.sub(rf"(?<=[A-Za-z]) *(?={target})", "，", text),
}


def lines():
    """(call, turn number, script text, prompt text, target word) for each line, prompt in Simplified."""
    from opencc import OpenCC

    simplify = OpenCC("t2s").convert
    for (call, number), target in LINES.items():
        turns = json.loads(SCRIPT_PATHS[call].read_text(encoding="utf-8"))["turns"]
        before = " ".join(turn["text"] for turn in turns[max(0, number - 3):number - 1])
        yield call, number, turns[number - 1]["text"], simplify(before) or None, target


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("references", type=Path)
    args = parser.parse_args()
    import mlx_whisper
    import numpy as np
    import soundfile as sf
    from huggingface_hub import snapshot_download
    from mlx_audio.tts.utils import load_model
    from scipy.signal import resample_poly

    pin = provenance()
    settings = {key: pin["settings"][key] for key in ("temperature", "top_p", "top_k", "max_tokens")}
    model = load_model(pin["model"]["repository"], revision=pin["model"]["revision"])
    whisper = snapshot_download(repo_id=MODEL, revision=REVISION, allow_patterns=["config.json", "weights.npz"])
    speak = spoken_text("zh", simplified=True, space_latin=True, zhe=True)
    normalize = scorers()
    args.out.mkdir(parents=True, exist_ok=True)
    rows = []
    for call, number, text, prompt, target in lines():
        for voice, reference in VOICES.items():
            reference_text = json.loads((args.references / f"{reference}.json").read_text(encoding="utf-8"))["text"]
            for turn_seed in range(SCRIPT_SEED + number - 1, SCRIPT_SEED + number - 1 + SEEDS):
                said = set()
                for variant, form in VARIANTS.items():
                    spoken = form(speak(text), target)
                    if spoken in said:
                        continue
                    said.add(spoken)
                    path = args.out / f"{call}-{number:02d}-{voice}-seed-{turn_seed}-{variant.replace(' ', '-')}.wav"
                    if not path.is_file():
                        result = list(model.generate(text=spoken, ref_audio=str(args.references / f"{reference}.wav"),
                                                     ref_text=reference_text, seed=turn_seed, **settings))[0]
                        audio = np.array(result.audio, dtype=np.float32).reshape(-1)
                        sf.write(path, level(resample_poly(audio, RATE, result.sample_rate).astype(np.float32)), RATE)
                    row = {"call": call, "turn": number, "target": target, "voice": voice, "turn_seed": turn_seed,
                           "variant": variant, "spoken": spoken, "clip": path.name}
                    for mode, given in (("alone", None), ("context", prompt)):
                        decoded = mlx_whisper.transcribe(str(path), path_or_hf_repo=whisper, language="zh",
                                                         temperature=0.0, condition_on_previous_text=False,
                                                         initial_prompt=given)["text"].strip()
                        errors, units = score_turn(normalize, "zh", text, decoded)
                        heard = "".join(normalize["zh"](target)) in "".join(normalize["zh"](decoded))
                        row[mode] = {"decoded": decoded, "heard": heard, "errors": errors, "units": units}
                    rows.append(row)
                    print(f"{call} {number} {voice} seed {turn_seed} {variant}: " + "; ".join(
                        f"{mode} {'heard' if row[mode]['heard'] else 'MISSED'} {target}, {row[mode]['errors']} errors: "
                        f"{row[mode]['decoded']}" for mode in ("alone", "context")), flush=True)
    (args.out / "boundary-check.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n",
                                                  encoding="utf-8")
    for mode in ("alone", "context"):
        print(f"\ntarget word heard, and Mandarin errors, per line and text form, decoded {mode}")
        for call, number, _, _, target in lines():
            cells = []
            for variant in VARIANTS:
                some = [row[mode] for row in rows if (row["call"], row["turn"], row["variant"]) == (call, number, variant)]
                if some:
                    cells.append(f"{variant} {sum(row['heard'] for row in some)}/{len(some)} "
                                 f"({sum(row['errors'] for row in some)} errors)")
            print(f"{call} {number} {target}: " + "; ".join(cells))


if __name__ == "__main__":
    main()
