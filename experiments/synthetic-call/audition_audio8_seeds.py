"""Speak Audio8-TTS's own voice on several seeds, with no reference clip, so a listener can pick a voice per speaker.

Usage: uv run audition_audio8_seeds.py OUT [--seeds 1-16] [--summary]
For each seed, Audio8 speaks the fixed Mandarin and English sentences of reference/audio8-voice.json with
no reference clip, seeded with that seed. Those clips go to OUT/seed-references/ (seed-NN-zh.wav,
seed-NN-en.wav, each with a .json of what it was spoken from) and are the references a chosen seed's
voice is copied from. Then, for each seed, OUT/seed-NN/ gets two calls in the collection's layout:
  sentences/  the two reference clips themselves, as a two-turn call
  handoff/    the handoff script with both speakers copied from that seed's Mandarin clip, Simplified
              text and turn seeds 7 plus the turn index, as generate_audio8.py voices the collection
so the English-word gate (check_voice.py) and check_voice_turns.py can run on every seed, and
compare_voices.py can play the seeds side by side. OUT/seed-pitch.json gives each clip's median pitch,
as a hint for sorting voices by gender; the listener decides. Seeds already auditioned are skipped.
With --summary, nothing is generated: it reads each seed's pitch, gate report (handoff/voice-check.json) and
turn report (voice-turns.json), and writes and prints OUT/seed-summary.json. These recordings are for choosing voices only; they are not part of the hashed collection.
"""
import argparse
import json
from pathlib import Path

from collection import SCRIPTS
from generate import RATE, assemble, level
from generate_audio8 import already_generated, generate, provenance, render_seed_references


def seed_list(text):
    """Parse '1-16' or '1,4,9' into a sorted list of seeds."""
    seeds = set()
    for part in text.split(","):
        low, _, high = part.partition("-")
        seeds.update(range(int(low), int(high or low) + 1))
    return sorted(seeds)


def median_pitch(audio, rate):
    """Median pitch in Hz over the clip's voiced 40 ms frames, by autocorrelation between 60 and 400 Hz."""
    import numpy as np

    size, hop = int(0.04 * rate), int(0.01 * rate)
    low, high = int(rate / 400), int(rate / 60)
    frames = [audio[start:start + size] for start in range(0, len(audio) - size, hop)]
    loudest = max(float(np.sqrt((frame ** 2).mean())) for frame in frames)
    pitches = []
    for frame in frames:
        if np.sqrt((frame ** 2).mean()) < 0.1 * loudest:
            continue
        frame = frame - frame.mean()
        correlation = np.correlate(frame, frame, "full")[size - 1:]
        lag = low + int(np.argmax(correlation[low:high]))
        if correlation[lag] > 0.5 * correlation[0]:
            pitches.append(rate / lag)
    return round(float(np.median(pitches)), 1) if pitches else None


def sentences_call(out, seed, references, pin):
    """Write a seed's two reference clips as a two-turn call, so the comparison page can play them."""
    import soundfile as sf
    from scipy.signal import resample_poly

    folder = out / "sentences"
    (folder / "turns").mkdir(parents=True, exist_ok=True)
    turns, clips = [], []
    for number, language in enumerate(("zh", "en"), 1):
        path, text = references[f"seed-{seed:02d}", language]
        audio, rate = sf.read(path, dtype="float32")
        clips.append(level(resample_poly(audio, RATE, rate).astype("float32")))
        sf.write(folder / "turns" / f"{number:02d}-A.wav", clips[-1], RATE)
        turns.append({"speaker": "A", "text": text, "gap_seconds": 0.6})
    assemble(folder, turns, clips, {"script": "seed sentences", "engine": "audio8", "language": "mixed",
                                    "seed": seed, "speakers": {"A": {"voice": f"seed-{seed:02d}"}},
                                    "model": {pin["model"]["repository"]: pin["model"]["revision"]}}, 0.0)


def summary(out, seeds):
    """Gather each seed's pitch, gate verdict and the English terms Whisper heard, turn by turn."""
    pitch = json.loads((out / "seed-pitch.json").read_text())
    rows = {}
    for seed in seeds:
        voice, folder = f"seed-{seed:02d}", out / f"seed-{seed:02d}"
        gate_path, turns_path = folder / "handoff" / "voice-check.json", folder / "voice-turns.json"
        gate = json.loads(gate_path.read_text(encoding="utf-8")) if gate_path.exists() else None
        turns = json.loads(turns_path.read_text(encoding="utf-8"))["turns"] if turns_path.exists() else []
        terms = [(turn["turn"], term, found) for turn in turns for term, found in turn["terms"]]
        rows[voice] = {"pitch_hz": pitch.get(voice),
                       "gate": None if gate is None else {"passed": gate["passed"], "hits": gate["hits"],
                                                          "mandarin_similarity": gate["mandarin_similarity"]},
                       "terms_heard": sum(found for *_, found in terms), "terms": len(terms),
                       "missed": [f"turn {number} {term}" for number, term, found in terms if not found],
                       "timeout_decodes": {turn["turn"]: turn["decoded"] for turn in turns
                                           if any(term == "timeout" for term, _ in turn["terms"])}}
    (out / "seed-summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for voice, row in rows.items():
        gate = "not run" if row["gate"] is None else ("PASS" if row["gate"]["passed"] else "FAIL")
        pitch = row["pitch_hz"] or {}
        print(f"{voice}: pitch zh {pitch.get('zh')} Hz en {pitch.get('en')} Hz, gate {gate}, "
              f"terms {row['terms_heard']}/{row['terms']}" + (f", missed {row['missed']}" if row["missed"] else ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--seeds", type=seed_list, default=seed_list("1-16"), help="for example 1-16 or 1,4,9")
    parser.add_argument("--summary", action="store_true", help="only gather the reports into seed-summary.json")
    args = parser.parse_args()
    if args.summary:
        return summary(args.out, args.seeds)
    import soundfile as sf
    from mlx_audio.tts.utils import load_model

    pin = provenance()
    model = load_model(pin["model"]["repository"], revision=pin["model"]["revision"])
    references = render_seed_references(args.out / "seed-references", args.seeds, pin, model)
    pitch = {}
    for seed in args.seeds:
        voice, out = f"seed-{seed:02d}", args.out / f"seed-{seed:02d}"
        pitch[voice] = {language: median_pitch(*sf.read(references[voice, language][0], dtype="float32"))
                        for language in ("zh", "en")}
        if not (out / "sentences" / "manifest.json").exists():
            sentences_call(out, seed, references, pin)
        if already_generated(out / "handoff", SCRIPTS["handoff"], 7, True):
            print(f"{voice}: handoff already voiced, skipping", flush=True)
            continue
        print(f"{voice}: voicing handoff", flush=True)
        speakers = {speaker: {"voice": voice} for speaker in json.loads(SCRIPTS["handoff"].read_text())["speakers"]}
        generate(model, SCRIPTS["handoff"], out / "handoff", references, pin, seed=7, simplified=True,
                 speakers=speakers)
    (args.out / "seed-pitch.json").write_text(json.dumps(pitch, indent=1) + "\n")
    for voice, value in pitch.items():
        print(f"{voice}: median pitch zh {value['zh']} Hz, en {value['en']} Hz")


if __name__ == "__main__":
    main()
