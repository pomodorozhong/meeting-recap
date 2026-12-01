"""Transcribe the synthetic collection's fourteen scripted calls with Apple's on-device recognizer (#112).

Usage: python3 -I experiments/apple-speech/run.py FIXTURES RUNS --locale declared|zh-TW

FIXTURES is the verified collection from experiments/synthetic-call/collection.py. `declared` uses zh-TW for the
Mandarin calls and en-US for the English ones, from each script's language; `zh-TW` uses zh-TW for every call, as an
app set to Taiwanese Mandarin would. Each call is written to RUNS/<call>/asr.json, in the shape score_transcripts.py
reads and with word timestamps in the shape the pipeline's attach step reads. Calls whose report already exists are
skipped. Run setup.sh once first: it builds the Swift recognizer and installs the two locales' models. Standard library
only. Plan and results: docs/experiments/2026-12-01-apple-speech-synthetic.md.
"""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import plistlib
import subprocess
import time
import unicodedata
import wave

HERE = Path(__file__).resolve().parent
SYNTHETIC = HERE.parent / "synthetic-call"
BINARY = HERE / ".build/release/AppleSpeech"
SERVICE = "localspeechrecognition"
ASSETS = Path("/System/Library/AssetsV2/com_apple_MobileAsset_UAF_Speech_AutomaticSpeechRecognition/purpose_auto")
# Apple's models can't be pinned to a revision; each report records the installed version and the macOS build.
MODELS = {"zh-TW": "com.apple.speech.asr.transcription.cmn", "en-US": "com.apple.speech.asr.transcription.en"}
DECLARED = {"zh": "zh-TW", "en": "en-US"}
SETTINGS = {"module": "SpeechTranscriber", "transcription_options": [], "reporting_options": [],
            "attribute_options": ["audioTimeRange"], "results": "final only"}
# The same order and folders as experiments/synthetic-call/collection.py.
SCRIPTS = {"script": "script.json", **{name: f"scripts/{name}.json" for name in (
    "handoff", "logistics", "stocktake", "scheduling", "design", "onboarding", "localization",
    "english-audit", "english-handoff", "english-design", "english-tabletop",
    "english-committee", "english-training")}}
# The Audio8 collection (decision 26). This experiment runs on it only.
HASHES = "reference/collection-sha256.json"
SAMPLE_SECONDS = 0.1


def digest(path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def verify(fixtures):
    """Refuse a fixture folder whose audio or scripts differ from the Audio8 collection's committed hashes."""
    expected = json.loads((SYNTHETIC / HASHES).read_text())
    mismatched = [name for name in SCRIPTS if not (fixtures / name / "call.wav").is_file()
                  or digest(fixtures / name / "call.wav") != expected[name]["call.wav"]]
    mismatched += [script for name, script in SCRIPTS.items()
                   if digest(SYNTHETIC / script) != expected[name]["script_sha256"]]
    if mismatched:
        raise ValueError(f"the fixtures don't match the Audio8 collection's hashes: {', '.join(mismatched)}")


def model_versions(assets=ASSETS):
    """The installed version of each locale's transcription model, from its asset's Info.plist."""
    found = {}
    for info in sorted(assets.glob("*.asset/Info.plist")):
        attributes = plistlib.loads(info.read_bytes()).get("MobileAssetProperties", {})
        found[attributes.get("AssetSpecifier")] = attributes.get("AssetVersion")
    return {locale: found.get(specifier) for locale, specifier in MODELS.items()}


def seconds(path):
    with wave.open(str(path)) as audio:
        return round(audio.getnframes() / audio.getframerate(), 3)


def punctuation(text):
    return all(unicodedata.category(c).startswith("P") for c in text)


def words(raw):
    """Whisper-shaped words: punctuation joins the word before it, and Latin words get a leading space."""
    out = []
    for item in raw:
        text = item["word"].strip()
        if not text:
            continue
        if punctuation(text):
            if out:
                out[-1]["word"] += text
            continue
        if text[:1].isascii() and text[:1].isalnum():
            text = " " + text
        out.append({"word": text, "start": item["start"], "end": item["end"]})
    return out


def report(raw, language):
    """asr.json: the text, and one segment per final result with its words. A result that is only punctuation (Apple
    sometimes ends a call with a lone full stop) has no word to carry it, so it is left out."""
    segments = [{"start": s["start"], "end": s["end"], "text": s["text"].strip(), "words": words(s["words"])}
                for s in raw["segments"] if not punctuation("".join(s["text"].split()))]
    joiner = " " if language == "en" else ""
    return {"text": joiner.join(s["text"] for s in segments if s["text"]), "segments": segments}


def footprints(pids):
    """Lifetime peak physical footprint, in bytes, of each process (rusage_info_v4)."""
    library = ctypes.CDLL("/usr/lib/libproc.dylib")
    found = {}
    for pid in pids:
        buffer = (ctypes.c_uint64 * 64)()
        if library.proc_pid_rusage(pid, 4, buffer) == 0:
            # After the 16-byte UUID, field 28 is ri_lifetime_max_phys_footprint.
            found[pid] = buffer[2 + 28]
    return found


def services():
    listed = subprocess.run(["pgrep", "-x", SERVICE], capture_output=True, text=True).stdout
    return {int(pid) for pid in listed.split()}


def measure(command):
    """Run the recognizer, sampling the lifetime peak footprint of the speech services it uses (the model runs there,
    not in the recognizer's own process), and of the recognizer itself."""
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    peaks = {}
    while process.poll() is None:
        for pid, peak in footprints(services() | {process.pid}).items():
            peaks[pid] = max(peaks.get(pid, 0), peak)
        time.sleep(SAMPLE_SECONDS)
    output, error = process.communicate()
    if process.returncode:
        raise RuntimeError(f"{' '.join(map(str, command))} failed: {error.strip()}")
    return json.loads(output), peaks.pop(process.pid, 0), peaks


def transcribe(fixtures, runs, locale_id, binary=BINARY):
    verify(fixtures)
    pending = [name for name in SCRIPTS if not (runs / name / "asr.json").exists()]
    if not pending:
        print("every call already has a report")
        return
    if not binary.exists():
        raise FileNotFoundError(f"{binary} is missing: run setup.sh first")
    versions = model_versions()
    for name in pending:
        script = json.loads((SYNTHETIC / SCRIPTS[name]).read_text())
        language = script.get("language", "zh")
        locale = DECLARED[language] if locale_id == "declared" else locale_id
        before = services()
        raw, client, service = measure([str(binary), str(fixtures / name / "call.wav"), locale])
        used = {pid: peak for pid, peak in service.items() if pid not in before} or service
        payload = {**report(raw, language), "audio_sha256": digest(fixtures / name / "call.wav"),
                   "script_sha256": digest(SYNTHETIC / SCRIPTS[name]),
                   "settings": {**SETTINGS, "locale_id": locale_id, "locale": raw["locale"]},
                   "model": {"locale": locale, "asset": MODELS[locale], "version": versions[locale]},
                   "macos": subprocess.run(["sw_vers", "-buildVersion"], capture_output=True, text=True).stdout.strip(),
                   "audio_seconds": seconds(fixtures / name / "call.wav"),
                   "elapsed_seconds": raw["elapsed_seconds"],
                   "client_peak_gb": round(client / 1e9, 3), "service_peak_gb": round(sum(used.values()) / 1e9, 3),
                   "peak_memory_gb": round((client + sum(used.values())) / 1e9, 3)}
        (runs / name).mkdir(parents=True, exist_ok=True)
        (runs / name / "asr.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
        print(f"{name} ({locale}): {len(payload['segments'])} results, "
              f"{sum(len(s['words']) for s in payload['segments'])} words in {raw['elapsed_seconds']:.1f}s, "
              f"peak {payload['peak_memory_gb']} GB", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fixtures", type=Path, metavar="FIXTURES")
    parser.add_argument("runs", type=Path, metavar="RUNS")
    parser.add_argument("--locale", choices=("declared", "zh-TW"), required=True)
    args = parser.parse_args()
    transcribe(args.fixtures, args.runs, args.locale)


if __name__ == "__main__":
    main()
