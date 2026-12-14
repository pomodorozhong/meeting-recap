"""Re-voice the existing collection scripts with Audio8-TTS-Realistic-0.6B, for comparison with the old voices.

Usage: uv run generate_audio8.py OUT [name ...] [--seed 7] [--simplified] [--space-latin] [--glue-latin]
       [--copy VOICE=SOURCE ...]
       [--sample VOICE=NAME ...] [--only-voice VOICE --reuse FOLDER]
Writes OUT/<name>/ for each named collection script (all fourteen by default), in the same
layout as generate.py. The scripts, turn order, gaps, levelling and mixing stay the same;
only the voices change. Audio8 has a single default voice and clones any other voice from a
reference clip and its transcript, so each old voice is cloned from a fixed sentence spoken
by that voice's own engine (the F5 voice from its pinned reference clip). The references are
kept in OUT/references/, each with a .json of the text, seed and engine it was spoken from, and are
spoken again when those change. A call already in OUT is skipped only if it was made with the same
seed and text form; otherwise the run stops. With --simplified, Mandarin turns are converted from Traditional to
Simplified characters with OpenCC t2s before speaking, as the F5 voice's frontend does; the
timed references keep the script's text. With --space-latin, a space is put between full-width punctuation
and a Latin letter that follows it (等一下，timeout becomes 等一下， timeout), since Audio8 garbles a word glued
to the comma. With --glue-latin, the space between a Chinese character and an English word is dropped on either
side (这个 sprint 原本 becomes 这个sprint原本), since Audio8 often says the Chinese word right after an English one
wrong (原本 as 玩本) when they are spaced; the space after full-width punctuation stays. Only an ASCII space between a
Chinese character and a letter is dropped, so a space next to a digit or a symbol stays (开 3D模型, C++ 很难, iOS 18 的),
as does a full-width space. --copy f5-news-female=vivian copies a collection voice from another Qwen or EmotiVoice voice's
reference instead of its own; give it once per voice. --sample f5-news-female=phone-call has that voice's
reference speak the named text in reference/audio8-samples.json instead of the usual sentence (Mandarin samples in Simplified characters). --only-voice
f5-news-female --reuse FOLDER voices only that voice's turns and copies every other turn from the same call in
FOLDER, which must have been made with the same seed (the reused turns keep the text form they were made with,
so reuse only turns whose text doesn't change). --picks reference/audio8-voice-picks.json voices each script with the
copy and sample picked for it (decision 24), using the file's seed and text options, and stops unless each copied
voice's reference clip has the audio hash the file pins. --zhe writes the particle 著 as 着 (留著 becomes 留着), which
OpenCC leaves as 著. These recordings are for comparing voices only; they are not part
of the hashed collection.
"""
import argparse
import json
from pathlib import Path
import re
import time

from collection import SCRIPT_PATHS, SCRIPTS, SCRIPTS_V2
from emoti_voice import VOICE_IDS as EMOTI_VOICES, provenance as emoti_provenance, render_turns
from f5_voice import VOICE_ID as F5_VOICE, provenance as f5_provenance, reference_path
from generate import LANGUAGES, MODEL as QWEN, RATE, assemble, level

HERE = Path(__file__).resolve().parent
PIN_PATH = HERE / "reference" / "audio8-voice.json"
SAMPLES_PATH = HERE / "reference" / "audio8-samples.json"
PICKS_PATH = HERE / "reference" / "audio8-voice-picks.json"


def provenance():
    """Read the Audio8 pins without loading the model."""
    return json.loads(PIN_PATH.read_text(encoding="utf-8"))


def references_needed(names, copies=None):
    """List the (voice, language) pairs whose references the named scripts need, after any copies."""
    copies = copies or {}
    needed = set()
    for name in names:
        script = json.loads(SCRIPT_PATHS[name].read_text())
        language = script.get("language", "zh")
        needed |= {(copies.get(speaker["voice"], speaker["voice"]), language) for speaker in script["speakers"].values()}
    return sorted(needed)


LATIN_AFTER_PUNCTUATION = re.compile(r"([，。！？、；：（）「」『』])(?=[A-Za-z])")
# OpenCC t2s keeps 著 because it is also the Simplified character for zhù (著名, 显著); everywhere else in the
# scripts it is the particle zhe (留著), which Simplified writes 着.
# A space between a Chinese character and a Latin letter, on either side.
LATIN_GAP = re.compile(r"(?<=[\u4e00-\u9fff]) +(?=[A-Za-z])|(?<=[A-Za-z]) +(?=[\u4e00-\u9fff])")
ZHE = re.compile(r"(?<![显卓土原名编巨专论遗新拙合译])著(?![作名称者])")


def text_form(language, simplified, space_latin=False, zhe=False, glue_latin=False):
    """How a call's Mandarin turns were written before speaking, as its manifest records it."""
    if language != "zh" or not (simplified or space_latin or zhe or glue_latin):
        return "as scripted"
    return ", ".join([*(["simplified (OpenCC t2s)"] if simplified else []),
                      *(["著 as 着 outside zhù words"] if zhe else []),
                      *(["space after full-width punctuation before a Latin letter"] if space_latin else []),
                      *(["no space between a Chinese character and a Latin letter"] if glue_latin else [])])


def spoken_text(language, simplified, space_latin=False, zhe=False, glue_latin=False):
    """Return the function that turns a script line into the exact text given to Audio8."""
    steps = []
    if language == "zh" and simplified:
        from opencc import OpenCC

        steps.append(OpenCC("t2s").convert)
    if language == "zh" and zhe:
        steps.append(lambda text: ZHE.sub("着", text))
    if language == "zh" and space_latin:
        steps.append(lambda text: LATIN_AFTER_PUNCTUATION.sub(r"\1 ", text))
    if language == "zh" and glue_latin:
        steps.append(lambda text: LATIN_GAP.sub("", text))

    def speak(text):
        for step in steps:
            text = step(text)
        return text
    return speak


def spoken_text_of(manifest):
    """The same function for a call this generator made, read from its manifest, or None for another engine."""
    if manifest.get("engine") != "audio8":
        return None
    form = manifest.get("text_form", "as scripted")
    return spoken_text(manifest.get("language", "zh"), "simplified" in form, "space after" in form, "著 as 着" in form,
                       "no space between" in form)


def already_generated(folder, script_path, seed, simplified, space_latin=False, copies=None, samples=None, zhe=False,
                      glue_latin=False):
    """Whether folder already holds this call made with these settings; stop if it holds other settings."""
    manifest_path = folder / "manifest.json"
    if not manifest_path.exists():
        return False
    manifest = json.loads(manifest_path.read_text())
    language = json.loads(script_path.read_text()).get("language", "zh")
    wanted = {"seed": seed, "text_form": text_form(language, simplified, space_latin, zhe, glue_latin),
              "copied_from": copies or None, "samples": samples or None}
    found = {key: manifest.get(key) for key in wanted}
    if found != wanted:
        raise SystemExit(f"{folder} was generated with {found}, not {wanted}; use another OUT folder")
    return True


def reference_text(voice, language, pin, samples):
    """The text a voice's reference speaks: a named sample if one is given for it, else the usual sentence."""
    if voice not in samples:
        return pin["reference_text"][language]
    sample = json.loads(SAMPLES_PATH.read_text(encoding="utf-8"))[samples[voice]]
    if sample["language"] != language:
        raise SystemExit(f"sample {samples[voice]} is in {sample['language']}, but {voice} needs {language}")
    if language != "zh":
        return sample["text"]
    from opencc import OpenCC

    return OpenCC("t2s").convert(sample["text"])


def reference_key(voice, language, pin, samples=None):
    """What a cached reference clip was spoken from: its text, seed and engine pin."""
    engine = emoti_provenance(voice)["models"] if voice in EMOTI_VOICES else {QWEN[0]: QWEN[1]}
    return {"text": reference_text(voice, language, pin, samples or {}), "seed": pin["reference_seed"],
            "engine": engine}


def cached(path, key):
    """Whether path holds a reference clip spoken from key, as recorded in its .json beside it."""
    record = path.with_suffix(".json")
    return path.exists() and record.exists() and json.loads(record.read_text(encoding="utf-8")) == key


def seed_reference_key(seed, language, pin):
    """What a clip in Audio8's own voice was spoken from: its text, seed, model and sampling settings."""
    settings = {key: pin["settings"][key] for key in ("temperature", "top_p", "top_k", "max_tokens")}
    return {"text": pin["reference_text"][language], "seed": seed, "reference": None,
            "engine": {pin["model"]["repository"]: pin["model"]["revision"]}, "settings": settings}


def render_seed_references(folder, seeds, pin, model):
    """Speak the reference sentence in each language with no reference clip, once per seed.

    Returns {("seed-NN", language): (wav path, transcript)}. Clips stay at Audio8's 44.1 kHz.
    """
    import numpy as np
    import soundfile as sf

    folder.mkdir(parents=True, exist_ok=True)
    references = {}
    for seed in seeds:
        for language in ("zh", "en"):
            key = seed_reference_key(seed, language, pin)
            path = folder / f"seed-{seed:02d}-{language}.wav"
            references[f"seed-{seed:02d}", language] = (path, key["text"])
            if cached(path, key):
                continue
            results = list(model.generate(text=key["text"], seed=seed, **key["settings"]))
            if len(results) != 1 or results[0].token_count >= key["settings"]["max_tokens"]:
                raise ValueError(f"seed {seed} ({language}): expected one complete result")
            sf.write(path, np.array(results[0].audio, dtype=np.float32).reshape(-1), results[0].sample_rate,
                     subtype="FLOAT")
            path.with_suffix(".json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"seed {seed} ({language}) reference written", flush=True)
    return references


def render_references(folder, needed, pin, samples=None):
    """Speak the reference sentence once per voice and language with that voice's own engine.

    Returns {(voice, language): (wav path, transcript)}. Clips stay at their engine's native
    rate; Audio8 resamples references to 44.1 kHz itself. samples maps a voice to a named sample text
    to speak instead of the usual sentence; its clip is named <voice>-<language>-<sample>.wav.
    """
    samples = samples or {}
    name = lambda voice, language: f"{voice}-{language}" + (f"-{samples[voice]}" if voice in samples else "")
    import numpy as np
    import soundfile as sf

    folder.mkdir(parents=True, exist_ok=True)
    references, missing = {}, []
    for voice, language in needed:
        if voice == F5_VOICE:
            f5 = f5_provenance()["reference"]
            references[voice, language] = (reference_path(f5), f5["text"])
            continue
        path = folder / f"{name(voice, language)}.wav"
        references[voice, language] = (path, reference_text(voice, language, pin, samples))
        if not cached(path, reference_key(voice, language, pin, samples)):
            missing.append((voice, language))
    seed = pin["reference_seed"]
    emoti = [(voice, language) for voice, language in missing if voice in EMOTI_VOICES]
    if emoti:
        turns = [{"speaker": str(i), "text": reference_text(voice, language, pin, samples)}
                 for i, (voice, language) in enumerate(emoti)]
        speakers = {str(i): {"voice": voice} for i, (voice, _) in enumerate(emoti)}
        with render_turns(turns, speakers, seed) as clips:
            for i, (voice, language) in enumerate(emoti):
                audio, rate = sf.read(clips[i], dtype="float32")
                sf.write(folder / f"{name(voice, language)}.wav", audio, rate, subtype="FLOAT")
    qwen_needed = [(voice, language) for voice, language in missing if voice not in EMOTI_VOICES]
    if qwen_needed:
        import mlx.core as mx
        from mlx_audio.tts.utils import load_model

        qwen = load_model(QWEN[0], revision=QWEN[1])
        for voice, language in qwen_needed:
            mx.random.seed(seed)
            audio = np.concatenate([np.array(result.audio, dtype=np.float32) for result in qwen.generate(
                text=reference_text(voice, language, pin, samples), voice=voice, lang_code=LANGUAGES[language])])
            sf.write(folder / f"{name(voice, language)}.wav", audio, qwen.sample_rate, subtype="FLOAT")
        del qwen
        mx.clear_cache()
    for voice, language in missing:
        (folder / f"{name(voice, language)}.json").write_text(
            json.dumps(reference_key(voice, language, pin, samples), ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"reference {voice} ({language}) written", flush=True)
    return references


def audio_sha256(path):
    """Hash a clip's decoded float32 samples, which stay the same when its WAV header doesn't."""
    import hashlib

    import numpy as np
    import soundfile as sf

    audio, _ = sf.read(path, dtype="float32")
    return hashlib.sha256(np.ascontiguousarray(audio).tobytes()).hexdigest()


def read_picks(path):
    """Read a picks file: {script: (copies, samples, pool name)}, plus its seed, text options and sha256.

    The file's "collection" is "original" (the default, the fourteen scripts) or "v2" (scripts-v2/). Every script of
    that collection with the picked voice must have a pick, and every pick must name a voice in the pool.
    """
    import hashlib

    raw = path.read_bytes()
    picks = json.loads(raw)
    collection = picks.get("collection", "original")
    if collection not in ("original", "v2"):
        raise SystemExit(f'{path.name}: "collection" is {collection!r}, not "original" or "v2"')
    scripts = {"original": SCRIPTS, "v2": SCRIPTS_V2}[collection]
    voice, pool = picks["voice"], picks["pool"]
    per_script = {}
    for name, pick in picks["picks"].items():
        if name not in scripts:
            raise SystemExit(f"{path.name}: {name} is not a {collection} collection script")
        if pick["voice"] not in pool:
            raise SystemExit(f"{path.name}: {name} picks {pick['voice']}, which is not in the pool")
        source = pool[pick["voice"]]
        samples = {} if source["sample"] == "usual" else {voice: source["sample"]}
        per_script[name] = ({voice: source["copied_from"]}, samples, pick["voice"])
    for name, script in scripts.items():
        voices = {speaker["voice"] for speaker in json.loads(script.read_text())["speakers"].values()}
        if voice in voices and name not in per_script:
            raise SystemExit(f"{path.name}: {name} has {voice} but no pick")
    options = set(picks["text_options"])
    unknown = options - {"--simplified", "--space-latin", "--zhe", "--glue-latin"}
    if unknown:
        raise SystemExit(f"{path.name}: unknown text options {sorted(unknown)}")
    return {"voice": voice, "pool": pool, "scripts": per_script, "names": list(scripts), "seed": picks["seed"],
            "simplified": "--simplified" in options, "space_latin": "--space-latin" in options,
            "zhe": "--zhe" in options, "glue_latin": "--glue-latin" in options, "file": path.name, "sha256": hashlib.sha256(raw).hexdigest()}


def check_pick_reference(picks, pick, references, language):
    """Stop unless the reference clip a pick copies from holds the audio the picks file pins."""
    source = picks["pool"][pick]
    path, _ = references[source["copied_from"], language]
    found = audio_sha256(path)
    if found != source["sample_audio_sha256"]:
        raise SystemExit(f"{path} does not hold the {pick} sample the picks pin: audio sha256 {found}, "
                         f"expected {source['sample_audio_sha256']}")


def generate(model, script_path, out, references, pin, seed=7, simplified=False, speakers=None, space_latin=False,
             copies=None, samples=None, only_voice=None, reuse=None, zhe=False, picked=None, glue_latin=False):
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly

    script = json.loads(script_path.read_text())
    speakers, turns = speakers or script["speakers"], script["turns"]
    language = script.get("language", "zh")
    copies = copies or {}
    speak = spoken_text(language, simplified, space_latin, zhe, glue_latin)
    settings = {key: pin["settings"][key] for key in ("temperature", "top_p", "top_k", "max_tokens")}
    (out / "turns").mkdir(parents=True, exist_ok=True)
    mx.reset_peak_memory()
    started = time.time()
    clips, report = [], []
    for i, turn in enumerate(turns):
        voice = speakers[turn["speaker"]]["voice"]
        file = f"{i + 1:02d}-{turn['speaker']}.wav"
        if only_voice and voice != only_voice:
            audio, _ = sf.read(reuse / out.name / "turns" / file, dtype="float32")
            clips.append(audio)
            sf.write(out / "turns" / file, audio, RATE)
            report.append({"index": i, "voice": voice, "reused_from": str(reuse)})
            continue
        reference, reference_text = references[copies.get(voice, voice), language]
        turn_started = time.time()
        results = list(model.generate(text=speak(turn["text"]), ref_audio=str(reference),
                                      ref_text=reference_text, seed=seed + i, **settings))
        if len(results) != 1:
            raise ValueError(f"turn {i + 1}: expected one result, got {len(results)}")
        result = results[0]
        if result.sample_rate != pin["settings"]["sample_rate"]:
            raise ValueError(f"expected {pin['settings']['sample_rate']} Hz speech, got {result.sample_rate}")
        audio = np.array(result.audio, dtype=np.float32).reshape(-1)
        clips.append(level(resample_poly(audio, RATE, result.sample_rate).astype(np.float32)))
        sf.write(out / "turns" / f"{i + 1:02d}-{turn['speaker']}.wav", clips[-1], RATE)
        capped = result.token_count >= settings["max_tokens"]
        report.append({"index": i, "voice": voice, "seconds": round(audio.size / result.sample_rate, 3),
                       "frames": result.token_count, "hit_token_limit": capped,
                       "elapsed_seconds": round(time.time() - turn_started, 2)})
        print(f"{i + 1}/{len(turns)} {turn['speaker']} {voice} {audio.size / result.sample_rate:.1f}s"
              + (" (hit the token limit)" if capped else ""), flush=True)
    elapsed = time.time() - started
    peak = round(mx.get_peak_memory() / 1e9, 2)
    (out / "audio8-report.json").write_text(json.dumps({"turns": report, "peak_memory_gb": peak}, indent=1))
    capped = [t["index"] + 1 for t in report if t.get("hit_token_limit")]
    if capped:
        print(f"warning: turns {capped} hit the token limit before ending", flush=True)
    assemble(out, turns, clips, {
        "script": script_path.name, "engine": "audio8",
        "model": {pin["model"]["repository"]: pin["model"]["revision"]},
        "voice_config": {"audio8": pin}, "language": language, "seed": seed, "speakers": speakers,
        "text_form": text_form(language, simplified, space_latin, zhe, glue_latin),
        **({"copied_from": copies} if copies else {}),
        **({"samples": samples} if samples else {}),
        **({"reused": {"voices other than": only_voice, "from": str(reuse)}} if only_voice else {}),
        **({"voice_pick": picked} if picked else {}),
        "audio8_references": {f"{voice}/{lang}": {"clip": Path(path).name, "text": text}
                              for (voice, lang), (path, text) in references.items()
                              if lang == language
                              and voice in {copies.get(s["voice"], s["voice"]) for s in speakers.values()}},
        "peak_memory_gb": peak}, elapsed)


def voice_picks(args):
    """Voice the named scripts (all fourteen by default) with each one's pick from args.picks."""
    picks = read_picks(args.picks)
    if args.seed not in (None, picks["seed"]):
        raise SystemExit(f"{picks['file']} was picked with seed {picks['seed']}, not {args.seed}")
    seed, options = picks["seed"], {key: picks[key] for key in ("simplified", "space_latin", "zhe", "glue_latin")}
    other = [name for name in args.names if name not in picks["names"]]
    if other:
        raise SystemExit(f"{picks['file']} is for another collection than {', '.join(other)}")
    plans = []
    for name in args.names or picks["names"]:
        copies, samples, pick = picks["scripts"].get(name, ({}, {}, None))
        if already_generated(args.out / name, SCRIPT_PATHS[name], seed, options["simplified"], options["space_latin"],
                             copies, samples, options["zhe"], options["glue_latin"]):
            print(f"{name}: already generated with these settings, skipping", flush=True)
            continue
        plans.append((name, copies, samples, pick))
    if not plans:
        return
    pin = provenance()
    references = {}
    for name, copies, samples, pick in plans:
        by_source = {copies.get(voice, voice): sample for voice, sample in samples.items()}
        references[name] = render_references(args.out / "references", references_needed([name], copies), pin,
                                             by_source)
        if pick:
            language = json.loads(SCRIPT_PATHS[name].read_text()).get("language", "zh")
            check_pick_reference(picks, pick, references[name], language)
    from mlx_audio.tts.utils import load_model

    model = load_model(pin["model"]["repository"], revision=pin["model"]["revision"])
    for name, copies, samples, pick in plans:
        print(f"{name}: voicing {SCRIPT_PATHS[name].name} with Audio8" + (f", {picks['voice']} from {pick}" if pick else ""),
              flush=True)
        picked = {"file": picks["file"], "sha256": picks["sha256"], "pick": pick} if pick else None
        generate(model, SCRIPT_PATHS[name], args.out / name, references[name], pin, seed, options["simplified"],
                 space_latin=options["space_latin"], copies=copies, samples=samples or None, zhe=options["zhe"],
                 picked=picked, glue_latin=options["glue_latin"])


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("names", nargs="*", choices=[[], *SCRIPT_PATHS], metavar="name",
                        help=f"scripts to voice (default: the fourteen collection scripts): {', '.join(SCRIPT_PATHS)}")
    parser.add_argument("--seed", type=int, default=None, help="sampling seed (default 7, or the picks file's)")
    parser.add_argument("--simplified", action="store_true",
                         help="speak Mandarin turns in Simplified characters, as the F5 voice does")
    parser.add_argument("--space-latin", action="store_true",
                        help="put a space between full-width punctuation and a Latin letter after it")
    parser.add_argument("--zhe", action="store_true", help="write the particle 著 as 着 after the Simplified conversion")
    parser.add_argument("--glue-latin", action="store_true",
                        help="drop the space between a Chinese character and a Latin letter on either side")
    parser.add_argument("--copy", action="append", default=[], metavar="VOICE=SOURCE",
                        help="copy a collection voice from another voice's reference, e.g. f5-news-female=vivian")
    parser.add_argument("--sample", action="append", default=[], metavar="VOICE=NAME",
                        help="speak this voice's reference from a named text in reference/audio8-samples.json")
    parser.add_argument("--only-voice", metavar="VOICE", help="voice only this voice's turns; needs --reuse")
    parser.add_argument("--reuse", type=Path, metavar="FOLDER", help="copy every other turn from FOLDER's calls")
    parser.add_argument("--picks", type=Path, metavar="FILE",
                        help="voice each script with its pick in FILE, e.g. reference/audio8-voice-picks.json")
    args = parser.parse_args()
    if bool(args.only_voice) != bool(args.reuse):
        parser.error("--only-voice and --reuse go together")
    if args.picks:
        if args.copy or args.sample or args.only_voice or args.simplified or args.space_latin or args.zhe \
                or args.glue_latin:
            parser.error("--picks sets the copies, samples and text options itself")
        return voice_picks(args)
    args.seed = 7 if args.seed is None else args.seed
    copies = dict(pair.split("=", 1) for pair in args.copy)
    samples = dict(pair.split("=", 1) for pair in args.sample)
    names = [name for name in (args.names or SCRIPTS)
             if not already_generated(args.out / name, SCRIPT_PATHS[name], args.seed, args.simplified, args.space_latin,
                                      copies, samples, args.zhe, args.glue_latin)
             or print(f"{name}: already generated with these settings, skipping", flush=True)]
    if args.reuse:
        for name in names:
            manifest = json.loads((args.reuse / name / "manifest.json").read_text(encoding="utf-8"))
            language = json.loads(SCRIPT_PATHS[name].read_text()).get("language", "zh")
            wanted = {"seed": args.seed}
            if {key: manifest.get(key) for key in wanted} != wanted:
                raise SystemExit(f"{args.reuse / name} was not made with {wanted}")
    if not names:
        return
    pin = provenance()
    needed = [(voice, language) for voice, language in references_needed(names, copies)
              if not args.only_voice or voice == copies.get(args.only_voice, args.only_voice)]
    by_source = {copies.get(voice, voice): name for voice, name in samples.items()}
    references = render_references(args.out / "references", needed, pin, by_source)
    from mlx_audio.tts.utils import load_model

    model = load_model(pin["model"]["repository"], revision=pin["model"]["revision"])
    for name in names:
        print(f"{name}: voicing {SCRIPT_PATHS[name].name} with Audio8", flush=True)
        generate(model, SCRIPT_PATHS[name], args.out / name, references, pin, args.seed, args.simplified,
                 space_latin=args.space_latin, copies=copies, samples=samples or None,
                 only_voice=args.only_voice, reuse=args.reuse, zhe=args.zhe, glue_latin=args.glue_latin)


if __name__ == "__main__":
    main()
