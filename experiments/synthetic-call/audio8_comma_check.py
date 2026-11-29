"""Speak handoff turn 10 as written and with a space after its full-width comma, and count how often Whisper hears timeout.

Usage: uv run audio8_comma_check.py OUT SEED_REFERENCES
SEED_REFERENCES is the seed-references/ folder of audition_audio8_seeds.py, only read. Seeds 1, 8 and 12's
Mandarin clips are the voices, with turn seeds 16 to 20 (turn 10's own seed in the collection is 16). Each
clip is decoded alone with the English-word gate's Whisper model and settings. OUT gets one WAV per clip and
comma-check.json with every decode.
"""
import argparse
import json
from pathlib import Path

from check_voice import MODEL, REVISION, contains_term
from generate import RATE, level
from generate_audio8 import LATIN_AFTER_PUNCTUATION, provenance

TURN = "等一下，timeout 的原因已經找到了嗎？"
VARIANTS = {"as written": TURN, "space after comma": LATIN_AFTER_PUNCTUATION.sub(r"\1 ", TURN)}
VOICES, TURN_SEEDS = (1, 8, 12), range(16, 21)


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
    from opencc import OpenCC
    from scipy.signal import resample_poly

    pin = provenance()
    settings = {key: pin["settings"][key] for key in ("temperature", "top_p", "top_k", "max_tokens")}
    model = load_model(pin["model"]["repository"], revision=pin["model"]["revision"])
    whisper = snapshot_download(repo_id=MODEL, revision=REVISION, allow_patterns=["config.json", "weights.npz"])
    simplify = OpenCC("t2s").convert
    args.out.mkdir(parents=True, exist_ok=True)
    rows = []
    for voice in VOICES:
        for turn_seed in TURN_SEEDS:
            for variant, text in VARIANTS.items():
                result = list(model.generate(text=simplify(text), ref_audio=str(args.references / f"seed-{voice:02d}-zh.wav"),
                                             ref_text=pin["reference_text"]["zh"], seed=turn_seed, **settings))[0]
                audio = np.array(result.audio, dtype=np.float32).reshape(-1)
                path = args.out / f"seed-{voice:02d}-turn-seed-{turn_seed}-{variant.replace(' ', '-')}.wav"
                sf.write(path, level(resample_poly(audio, RATE, result.sample_rate).astype(np.float32)), RATE)
                decoded = mlx_whisper.transcribe(str(path), path_or_hf_repo=whisper, language="zh", temperature=0.0,
                                                 condition_on_previous_text=False)["text"].strip()
                rows.append({"voice": f"seed-{voice:02d}", "turn_seed": turn_seed, "variant": variant,
                             "heard": contains_term(decoded, "timeout"), "decoded": decoded})
                print(f"{rows[-1]['voice']} turn seed {turn_seed} {variant}: {decoded}", flush=True)
    (args.out / "comma-check.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for variant in VARIANTS:
        heard = [row["heard"] for row in rows if row["variant"] == variant]
        print(f"{variant}: timeout heard in {sum(heard)} of {len(heard)}")


if __name__ == "__main__":
    main()
