"""Build or verify the seventeen seed-7 synthetic recordings.

The collection is voiced with Audio8 as decision 26 says, each call in its own process from the picks in
reference/audio8-voice-picks.json, and pinned in reference/collection-sha256.json. --voices original builds the
collection as it was before, with the voices of decisions 8 and 9, pinned in reference/collection-sha256-original.json;
the results published before decision 26 were made on it. Without --voices, a collection already in ROOT is checked
against the hashes of the voices it was made with, so runners that call --check work on either. --record writes the hash file for a collection built with
voices that have none yet, instead of checking against it.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

from generate import voice_configuration

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
RATE = 16000
SCRIPTS = {
    "script": HERE / "script.json",
    "handoff": HERE / "scripts/handoff.json",
    "logistics": HERE / "scripts/logistics.json",
    "stocktake": HERE / "scripts/stocktake.json",
    "scheduling": HERE / "scripts/scheduling.json",
    "design": HERE / "scripts/design.json",
    "onboarding": HERE / "scripts/onboarding.json",
    "localization": HERE / "scripts/localization.json",
    "english-audit": HERE / "scripts/english-audit.json",
    "english-handoff": HERE / "scripts/english-handoff.json",
    "english-design": HERE / "scripts/english-design.json",
    "english-tabletop": HERE / "scripts/english-tabletop.json",
    "english-committee": HERE / "scripts/english-committee.json",
    "english-training": HERE / "scripts/english-training.json",
}
# The new collection's scripts, written from the backgrounds in backgrounds/; not part of the collection above.
SCRIPTS_V2 = {path.stem: path for path in sorted((HERE / "scripts-v2").glob("*.json"))}
SCRIPT_PATHS = {**SCRIPTS, **SCRIPTS_V2}
REFERENCES = {"audio8": HERE / "reference/collection-sha256.json",
              "original": HERE / "reference/collection-sha256-original.json"}
REFERENCE = REFERENCES["audio8"]
PICKS = HERE / "reference/audio8-voice-picks.json"
PAYLOADS = ("call.wav", "transcript.json", "segments.json")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def samples(path):
    audio, rate = sf.read(path, dtype="float32")
    if rate != RATE or audio.ndim != 1:
        raise ValueError(f"expected 16 kHz mono: {path}")
    return audio


def channel(source, segments):
    """Attenuate B by 14 dB, then add seeded stationary noise at -42 dBFS RMS."""
    audio = samples(source / "call.wav")
    for seg in segments:
        if seg["speaker_id"] == "B":
            start, end = (round(seg[key] * RATE) for key in ("start_seconds", "end_seconds"))
            audio[start:end] *= 10 ** (-14 / 20)
    audio += np.random.default_rng(7).normal(0, 10 ** (-42 / 20), len(audio)).astype("float32")
    return audio, segments


def overlap(source, segments):
    """Advance every second handoff by up to 1 s, capped at half of either turn."""
    clean = samples(source / "call.wav")
    pieces, shifted = [], []
    end = 0
    for i, seg in enumerate(segments):
        a, b = (round(seg[key] * RATE) for key in ("start_seconds", "end_seconds"))
        piece = clean[a:b]
        start = RATE // 2 if not i else end + round(0.3 * RATE)
        if i % 2:
            start = end - min(RATE, len(pieces[-1][1]) // 2, len(piece) // 2)
        pieces.append((start, piece))
        end = start + len(piece)
        shifted.append(dict(seg, start_seconds=start / RATE, end_seconds=end / RATE))
    audio = np.zeros(end + RATE // 2, dtype="float32")
    for start, piece in pieces:
        audio[start:start + len(piece)] += piece
    return audio, shifted


CONTROLS = {"handoff-channel": ("handoff", channel), "logistics-overlap": ("logistics", overlap),
            "silence": (None, None)}


def write_control(root, name, out):
    parent, transform = CONTROLS[name]
    manifest = {"condition": name}
    segments, turns = [], []
    if parent is None:
        audio = np.zeros(12 * RATE, dtype="float32")
    else:
        source = root / parent
        manifest["parent_call_sha256"] = digest(source / "call.wav")
        audio, segments = transform(source, load(source / "segments.json"))
        for turn, seg in zip(load(source / "transcript.json")["segments"], segments, strict=True):
            turns.append(dict(turn, start=seg["start_seconds"], end=seg["end_seconds"]))
    out.mkdir()
    audio *= min(1, 0.999 / max(1e-9, float(np.abs(audio).max())))
    sf.write(out / "call.wav", audio, RATE, subtype="PCM_16")
    manifest.update(duration_seconds=len(audio) / RATE, call_sha256=digest(out / "call.wav"))
    transcript = {"segments": turns, "text": "".join(t["text"] for t in turns)}
    for file, data in (("manifest", manifest), ("segments", segments), ("transcript", transcript)):
        (out / f"{file}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def audio8_fields(name, data):
    """The manifest fields an Audio8 call voiced from the picks must have."""
    from generate_audio8 import provenance, read_picks, text_form

    picks, pin = read_picks(PICKS), provenance()
    copies, samples, pick = picks["scripts"].get(name, ({}, {}, None))
    language = data.get("language", "zh")
    return {"engine": "audio8", "model": {pin["model"]["repository"]: pin["model"]["revision"]},
            "voice_config": {"audio8": pin}, "language": language,
            "text_form": text_form(language, picks["simplified"], picks["space_latin"], picks["zhe"],
                                   picks["glue_latin"]),
            "copied_from": copies or None, "samples": samples or None,
            "voice_pick": {"file": picks["file"], "sha256": picks["sha256"], "pick": pick} if pick else None}


def verify(folder, name, reference, voices="audio8", root=None):
    """Check exact audio and references, plus provenance. Elapsed time is machine-specific.

    With reference None, check only the provenance, and each control's parent against the call in root, for --record.
    """
    expected = reference[name] if reference is not None else None
    for file in PAYLOADS if expected else ():
        if digest(folder / file) != expected[file]:
            raise ValueError(f"{name}/{file} differs from the reference collection")
    fields = {"call_sha256": expected["call.wav"]} if expected else {}
    if name in SCRIPTS:
        script = SCRIPTS[name]
        data = load(script)
        speakers = data["speakers"]
        fields.update(script=script.name, speakers=speakers, seed=7)
        fields.update(audio8_fields(name, data) if voices == "audio8"
                      else voice_configuration(speakers, data.get("language")))
    else:
        fields["condition"] = name
        parent, _ = CONTROLS[name]
        if parent:
            fields["parent_call_sha256"] = (reference[parent]["call.wav"] if reference is not None
                                            else digest(root / parent / "call.wav"))
    manifest = load(folder / "manifest.json")
    duration = manifest.get("duration_seconds")
    if (any(manifest.get(key) != value for key, value in fields.items()) or not isinstance(duration, (int, float))
            or not math.isclose(duration, sf.info(folder / "call.wav").duration, rel_tol=0, abs_tol=0.001)):
        raise ValueError(f"{name}/manifest.json does not describe the reference recording")


def voice_call(name, staged, voices, root):
    """Generate one scripted call into staged, in a process of its own."""
    if voices == "original":
        subprocess.run([sys.executable, HERE / "generate.py", SCRIPTS[name], staged, "7"], check=True)
        return
    # generate_audio8.py writes OUT/<name>/ and keeps the reference clips in OUT/references/, so voice into a
    # persistent staging folder, which also caches the references, and move the finished call into place.
    out = root / ".audio8-staging"
    subprocess.run([sys.executable, HERE / "generate_audio8.py", out, name, "--picks", PICKS], check=True)
    (out / name).rename(staged)


def record(root, reference_path):
    """Write the hash file for the collection in root."""
    reference = {}
    for name in (*SCRIPTS, *CONTROLS):
        reference[name] = {file: digest(root / name / file) for file in PAYLOADS}
        if name in SCRIPTS:
            reference[name]["script_sha256"] = digest(SCRIPTS[name])
    reference_path.write_text(json.dumps(reference, indent=1) + "\n")
    print(f"recorded {reference_path.name}", flush=True)


def detect_voices(root):
    """Which collection root holds, from its handoff call's manifest: audio8 unless that call was made otherwise."""
    manifest = root / "handoff" / "manifest.json"
    if manifest.exists() and load(manifest).get("engine") != "audio8":
        return "original"
    return "audio8"


def build(root, *, check_only=False, voices=None, record_hashes=False):
    voices = voices or detect_voices(root)
    reference_path = REFERENCES[voices]
    if record_hashes:
        if reference_path.exists():
            raise ValueError(f"{reference_path.name} exists; --record only writes a missing hash file")
        reference = None
    else:
        reference = load(reference_path)
        for name, script in SCRIPTS.items():
            if digest(script) != reference[name]["script_sha256"]:
                raise ValueError(f"{script.name} differs from the reference collection")
    if not check_only:
        root.mkdir(parents=True, exist_ok=True)
    for name in (*SCRIPTS, *CONTROLS):
        target = root / name
        if check_only or target.exists() or target.is_symlink():
            verify(target, name, reference, voices, root)
            print(f"verified {name}", flush=True)
            continue
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            staged = Path(tmp) / name
            if name in SCRIPTS:
                voice_call(name, staged, voices, root)
            else:
                write_control(root, name, staged)
            verify(staged, name, reference, voices, root)
            staged.rename(target)
        print(f"created {name}", flush=True)
    if record_hashes:
        record(root, reference_path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=HERE / "out")
    parser.add_argument("--check", action="store_true", help="verify existing files without generating audio")
    parser.add_argument("--voices", choices=sorted(REFERENCES),
                        help="audio8 (the collection, decision 26) or original (the voices before it); by default, "
                             "the voices of a collection already in ROOT, else audio8")
    parser.add_argument("--record", action="store_true", help="write the missing hash file instead of checking it")
    args = parser.parse_args()
    try:
        build(args.root, check_only=args.check, voices=args.voices, record_hashes=args.record)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")
