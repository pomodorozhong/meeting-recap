#!/usr/bin/env python3
"""Saved recording -> speaker-labeled Traditional Chinese Markdown transcript -> local recap.

  setup                      download the pinned models (needs the network once)
  run AUDIO OUT [--resume]   run every stage into a new output folder, offline
                             (Desert Ant Labs Who labels speakers; --diarizer sortformer uses Sortformer)
  record RECORDING OUT       record a call (system audio and microphone) until Ctrl-C, mix the two tracks, then run
  render OUT                 rebuild transcript.md after editing OUT/speakers.json
  summarize OUT [--replace]  rerun the recap with the current speaker names
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import pins
import pipeline

HERE = Path(__file__).resolve().parent
RECORDER = HERE.parents[1] / "capture" / "record.swift"
STAGES = ("convert", "asr", "diarize", "attach", "transcript", "summary")
DIARIZERS = {"sortformer": f"FluidAudio Sortformer, fluidaudiocli@{pins.FLUIDAUDIO_REVISION}",
             "who": f"{pins.WHO_WEIGHTS}, desert-ant-core@{pins.WHO_SDK_REVISION}"}
# Decision 27: on the Audio8 collection, Turbo with the split invented a different fragment at the stretch before a
# digital pause, and raised Mandarin error instead of lowering it.
TURBO_SPLIT_REFUSAL = ("--split-digital-pauses requires --asr large-v3: Turbo invents a different fragment at the "
                       "stretch before a digital pause (decision 27)")
RAW_DIARIZATION = {"sortformer": "sortformer.raw.json", "who": "who.raw.json"}
# Set on 2026-12-08 by the project owner: each stage's peak memory stays under 5 GB (decision 28).
STAGE_LIMIT_BYTES = 5 * 10**9


class StageError(Exception):
    pass


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def write_atomic(path, content):
    """Write text or JSON beside its destination, then rename, so a crash never leaves half a file."""
    path = Path(path)
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=1) + "\n"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.",
                                     delete=False) as handle:
        handle.write(text)
    os.replace(handle.name, path)


def git_commit():
    try:
        commit = subprocess.run(["git", "-C", str(HERE), "rev-parse", "HEAD"], capture_output=True, text=True,
                                check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(HERE), "status", "--porcelain", "--", "."], capture_output=True,
                               text=True, check=True).stdout.strip()
        return commit + ("-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def first_line(argv):
    """The first output line of a version or sysctl command, or "unknown" when it can't run."""
    try:
        result = subprocess.run(argv, capture_output=True, text=True, check=True)
        return (result.stdout or result.stderr).strip().splitlines()[0]
    except (OSError, subprocess.CalledProcessError, IndexError):
        return "unknown"


def environment():
    """The tool versions and hardware a run's numbers depend on."""
    from importlib import metadata

    def package(name):
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            return "unknown"

    memory = first_line(["sysctl", "-n", "hw.memsize"])
    return {"macos": platform.mac_ver()[0] or "unknown", "mac_model": first_line(["sysctl", "-n", "hw.model"]),
            "chip": first_line(["sysctl", "-n", "machdep.cpu.brand_string"]),
            "memory_gb": round(int(memory) / 2**30) if memory.isdigit() else "unknown",
            "python": platform.python_version(),
            "mlx": package("mlx"), "mlx_whisper": package("mlx-whisper"), "mlx_lm": package("mlx-lm"),
            "swift": first_line(["swift", "--version"]), "ffmpeg": first_line(["ffmpeg", "-version"])}


def parse_time(path):
    """Wall time, peak RSS and peak memory footprint from `/usr/bin/time -l -o`."""
    text = Path(path).read_text()
    found = {}
    for key, pattern in (("wall_seconds", r"([\d.]+) real"), ("max_rss_bytes", r"(\d+)\s+maximum resident set size"),
                         ("peak_footprint_bytes", r"(\d+)\s+peak memory footprint")):
        match = re.search(pattern, text)
        if match:
            found[key] = float(match.group(1)) if key == "wall_seconds" else int(match.group(1))
    return found


def measured(out, name, argv, env=None):
    """Run one stage's process under /usr/bin/time -l; its output goes to logs/<name>.log."""
    logs = out / "logs"
    logs.mkdir(exist_ok=True)
    log, timing = logs / f"{name}.log", logs / f"{name}.time"
    with open(log, "w") as handle:
        code = subprocess.run(["/usr/bin/time", "-l", "-o", str(timing), *argv], stdout=handle,
                              stderr=subprocess.STDOUT, env=env, cwd=HERE).returncode
    stats = parse_time(timing) if timing.exists() else {}
    if code != 0:
        tail = log.read_text(errors="replace").strip().splitlines()[-5:]
        raise StageError(f"exited with code {code}; last lines of logs/{name}.log:\n  " + "\n  ".join(tail))
    return stats


def python_stage(out, name, script, *args):
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONUNBUFFERED": "1"}
    return measured(out, name, [sys.executable, str(HERE / script), *map(str, args)], env)


def peak_bytes(record):
    """A stage's peak: the larger of its process's peak footprint and MLX's own peak, since the footprint can miss
    memory the GPU holds; 0 for a stage run inside recap.py."""
    return max(record.get(key) or 0 for key in ("peak_bytes", "peak_footprint_bytes", "mlx_peak_bytes"))


def peaks(stages):
    """The memory check written to stages.json: each stage's peak, the highest, and whether all stay under the limit.

    Each peak is worked out from the record, so a stage recorded before `peak_bytes` existed still counts."""
    found = {name: peak_bytes(record) for name, record in stages.items() if peak_bytes(record)}
    highest = max(found, key=found.get, default=None)
    return {"stages": found, "highest_stage": highest, "highest_bytes": found.get(highest, 0),
            "limit_bytes": STAGE_LIMIT_BYTES, "within_limit": all(b < STAGE_LIMIT_BYTES for b in found.values())}


class Run:
    """One output folder: its manifest (run.json) and stage records (stages.json)."""

    def __init__(self, out):
        self.out = Path(out)
        self.stages_path = self.out / "stages.json"
        self.stages = read_json(self.stages_path) if self.stages_path.exists() else {}

    def done(self, name):
        record = self.stages.get(name, {})
        return record.get("status") == "completed" and all(
            (self.out / f).exists() and sha256(self.out / f) == digest for f, digest in record["outputs"].items())

    def stage(self, name, action, outputs):
        """Run `action()` and record its status, timing and output digests; a failure keeps earlier outputs."""
        record = {"status": "running", "started_at": now()}
        self.stages[name] = record
        write_atomic(self.stages_path, self.stages)
        print(f"[{name}] started", flush=True)
        started = time.monotonic()
        try:
            stats = action() or {}
            missing = [f for f in outputs if not (self.out / f).exists()]
            if missing:
                raise StageError(f"did not write {', '.join(missing)}")
        except Exception as error:  # any failure is recorded against this stage before it is reported
            record.update(status="failed", seconds=round(time.monotonic() - started, 2),
                          error=f"{type(error).__name__}: {error}")
            write_atomic(self.stages_path, self.stages)
            raise StageError(f"stage {name} failed: {error}") from None
        record.update(status="completed", seconds=round(time.monotonic() - started, 2), **stats,
                      outputs={f: sha256(self.out / f) for f in outputs})
        if peak_bytes(record):
            record["peak_bytes"] = peak_bytes(record)
        self.stages["peaks"] = peaks({k: v for k, v in self.stages.items() if k in STAGES})
        write_atomic(self.stages_path, self.stages)
        print(f"[{name}] completed in {record['seconds']:.1f} s", flush=True)


def prepare(audio, out, resume, diarizer="who", weights_sha256=None, language="zh", asr_model="large-v3",
            split_digital_pauses=False, keep_asr_segments=False):
    audio, out = Path(audio).resolve(), Path(out).resolve()
    if not audio.is_file():
        raise ValueError(f"{audio} is not a file")
    if HERE.parents[2] in out.parents or out == HERE.parents[2]:
        raise ValueError("the output folder must be outside the Git checkout; recordings and transcripts stay private")
    digest = sha256(audio)
    if out.exists() and any(out.iterdir()):
        if not resume:
            raise ValueError(f"{out} already exists and is not empty; choose a new folder, or pass --resume "
                             "to continue the run in it")
        manifest = read_json(out / "run.json")
        if manifest["input_sha256"] != digest:
            raise ValueError(f"{out} holds a run of a different recording; choose a new folder")
        if manifest.get("diarizer", "sortformer") != diarizer:
            raise ValueError(f"{out} was run with --diarizer {manifest.get('diarizer', 'sortformer')}; "
                             "resume it with the same diarizer, or choose a new folder")
        if manifest.get("split_digital_pauses", False) != split_digital_pauses:
            raise ValueError("resume with the original digital-pause setting or choose a new output folder")
        if manifest.get("asr_model", "large-v3") != asr_model:
            raise ValueError("resume with the original ASR model or choose a new output folder")
        if pins.is_qwen(asr_model) and manifest["models"].get("asr_aligner") != "@".join(pins.QWEN_ALIGNER):
            raise ValueError("resume with the original forced aligner or choose a new output folder")
        if manifest.get("language", "zh") != language:
            raise ValueError("resume with the original ASR language or choose a new output folder")
        if manifest.get("keep_asr_segments", False) != keep_asr_segments:
            raise ValueError("resume with the original ASR line format or choose a new output folder")
        return audio, out
    if resume:
        raise ValueError(f"{out} has no run to resume")
    out.mkdir(parents=True, exist_ok=True)
    write_atomic(out / "run.json", {
        "pipeline": "whisper-sortformer", "code_commit": git_commit(), "created_at": now(),
        "input_name": audio.name, "input_sha256": digest, "diarizer": diarizer, "language": language,
        "asr_model": asr_model, "split_digital_pauses": split_digital_pauses, "keep_asr_segments": keep_asr_segments,
        "models": {"asr": "@".join(pins.ASR_MODELS[asr_model]),
                   **({"asr_aligner": "@".join(pins.QWEN_ALIGNER)} if pins.is_qwen(asr_model) else {}),
                   "diarization": DIARIZERS[diarizer], "diarization_weights_sha256": weights_sha256,
                   "summary": f"{pins.SUMMARY_REPO}@{pins.SUMMARY_REVISION}"},
        "summary_setting": pins.RECAP_SETTING, "summary_fix": pins.RECAP_FIX,
        "machine": {"platform": platform.platform(), "processor": platform.processor()},
        "environment": environment()})
    return audio, out


def convert(audio, out):
    partial = out / ".audio.partial.wav"
    stats = measured(out, "convert", ["ffmpeg", "-nostdin", "-y", "-i", str(audio), "-ac", "1", "-ar", "16000",
                                      "-c:a", "pcm_f32le", str(partial)])
    os.replace(partial, out / "audio.wav")
    return stats


def duration(out):
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                            str(out / "audio.wav")], capture_output=True, text=True, check=True)
    return float(probe.stdout.strip())


def asr(out, language="zh", model="large-v3", split_pauses=False):
    partial = out / ".asr.partial.json"
    stats = python_stage(out, "asr", "asr_stage.py", out / "audio.wav", partial, language, model,
                         "split" if split_pauses else "whole")
    data = read_json(partial)
    stats["mlx_peak_bytes"] = data["mlx_peak_bytes"]
    if "skipped" in data:
        stats["skipped"] = data["skipped"]
    warning = (data.get("language_check") or {}).get("warning")
    if warning:  # #53: a wrong --language gives a translated or empty transcript with no error, so say so
        stats["language_warning"] = warning
        print(f"warning: {warning}", file=sys.stderr, flush=True)
    os.replace(partial, out / "asr.json")
    return stats


def diarize(out, diarizer="who"):
    return who(out) if diarizer == "who" else sortformer(out)


def who(out):
    if not pins.WHO_CLI.exists():
        raise StageError(f"{pins.WHO_CLI.name} is not built; run `swift build -c release --product who-diarize` "
                         "in the pipeline folder")
    raw = out / "who.raw.json"
    raw.unlink(missing_ok=True)
    # Refuses to download when the weights are missing; each load sends the SDK's licence check, no audio.
    stats = measured(out, "diarize", [str(pins.WHO_CLI), str(out / "audio.wav"), str(raw), str(pins.who_models())])
    if not raw.exists():
        raise StageError("Who wrote no output; see logs/diarize.log")
    data = read_json(raw)
    stats.update(load_seconds=data["load_seconds"], diarize_seconds=data["diarize_seconds"])
    write_atomic(out / "diarization.json", pipeline.who_segments(data))
    return stats


def sortformer(out):
    if not pins.FLUIDAUDIO_CLI.exists():
        raise StageError(f"{pins.FLUIDAUDIO_CLI.name} is not built; run `swift build -c release --product "
                         "fluidaudiocli` in the pipeline folder")
    raw = out / "sortformer.raw.json"
    raw.unlink(missing_ok=True)
    stats = measured(out, "diarize", [str(pins.FLUIDAUDIO_CLI), "sortformer", str(out / "audio.wav"),
                                      "--output", str(raw)])
    # fluidaudiocli exits 0 even when it fails, so its output file is the only success signal.
    if not raw.exists():
        tail = (out / "logs/diarize.log").read_text(errors="replace").strip().splitlines()[-3:]
        raise StageError("Sortformer wrote no output; last lines of logs/diarize.log:\n  " + "\n  ".join(tail))
    write_atomic(out / "diarization.json", pipeline.sortformer_segments(read_json(raw)))
    return stats


def attach(out, keep_segments=False):
    turns = pipeline.attach(read_json(out / "asr.json"), read_json(out / "diarization.json"),
                            keep_segments=keep_segments)
    write_atomic(out / "turns.json", turns)
    if not (out / "speakers.json").exists():  # never replace names the user already edited
        write_atomic(out / "speakers.json", pipeline.default_speakers(turns))


def named(out):
    turns = read_json(out / "turns.json")
    labels = pipeline.check_speakers(read_json(out / "speakers.json"), turns)
    from opencc import OpenCC

    convert = OpenCC("s2tw").convert
    return pipeline.named_turns(turns, labels, convert)


def transcript(out):
    write_atomic(out / "transcript.md", pipeline.transcript_markdown(named(out), duration(out)))


def record_recap(out):
    """Make run.json name the recap about to run: a folder started before decision 28 names Qwen3.5 9B."""
    manifest = read_json(out / "run.json")
    current = {"summary": f"{pins.SUMMARY_REPO}@{pins.SUMMARY_REVISION}", "summary_setting": pins.RECAP_SETTING,
               "summary_fix": pins.RECAP_FIX}
    if (manifest["models"].get("summary"), manifest.get("summary_setting"), manifest.get("summary_fix")) != tuple(
            current.values()):
        manifest["models"]["summary"] = current.pop("summary")
        write_atomic(out / "run.json", {**manifest, **current})


def summary(out, replace=False):
    if not replace and (out / "summary.md").exists():
        raise StageError("summary.md already exists; pass --replace to write a new one")
    lines = pipeline.transcript_lines(named(out))
    if not lines:
        asr_path = out / "asr.json"
        if asr_path.is_file() and read_json(asr_path).get("skipped") == "digital_silence":
            write_atomic(out / "summary.json", {"model": None, "skipped": "digital_silence", "replies": [],
                         "notes": {k: [] for k in pipeline.SECTIONS}, "speakers_sha256": sha256(out / "speakers.json"),
                         "checks": {"evidence_dropped": 0, "items_without_evidence": 0}})
            write_atomic(out / "summary.md", "# Meeting recap\n\nThe recording is digitally silent.\n")
            return {"skipped": "digital_silence", "mlx_peak_bytes": 0}
        raise StageError("the transcript is empty; there is nothing to summarize")
    write_atomic(out / ".summary-input.json", lines)
    record_recap(out)
    partial = out / ".summary.partial.json"
    stats = python_stage(out, "summary", "summary_stage.py", out / ".summary-input.json", partial)
    raw = read_json(partial)
    notes = raw["notes"]  # cited lines already mapped to timestamps and checked against the transcript
    raw["checks"] = raw.pop("evidence")
    raw["speakers_sha256"] = sha256(out / "speakers.json")
    stats["mlx_peak_bytes"] = raw["mlx_peak_bytes"]
    write_atomic(out / "summary.json", raw)
    write_atomic(out / "summary.md", pipeline.summary_markdown(notes))
    partial.unlink()
    (out / ".summary-input.json").unlink()
    return stats


def check_out(out):
    """Refuse an output folder inside the checkout or already holding files, before anything is recorded."""
    out = Path(out).resolve()
    if HERE.parents[2] in out.parents or out == HERE.parents[2]:
        raise ValueError("the output folder must be outside the Git checkout; recordings and transcripts stay private")
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"{out} already exists and is not empty; choose a new folder")


def mix(recording):
    """The recorder's two tracks as one 16 kHz mono file for the pipeline: system audio downmixed, plus the mic.

    The recorder writes both on one timeline and pads them to the same length, so they add sample for sample. The mix
    is 32-bit float and not normalized, so neither side is turned down and the file itself keeps loud overlaps
    unclipped; the ASR stage decodes it to 16-bit, which clips any sum above full scale."""
    recording = Path(recording)
    partial, mixed = recording / ".mixed.partial.wav", recording / "mixed.wav"
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(recording / "system.m4a"),
                    "-i", str(recording / "mic.m4a"), "-filter_complex",
                    "[0:a]aformat=channel_layouts=mono[system];[system][1:a]amix=inputs=2:duration=longest:normalize=0",
                    "-ar", "16000", "-c:a", "pcm_f32le", str(partial)], check=True)
    os.replace(partial, mixed)
    return mixed


def record(args):
    """Record with experiments/capture/record.swift until Ctrl-C, mix its tracks, then run every stage on the mix."""
    recording, out = Path(args.recording).resolve(), Path(args.out).resolve()
    check_out(args.out)
    if recording == out or recording in out.parents or out in recording.parents:
        raise ValueError("RECORDING and OUT must be separate folders, neither inside the other")
    if recording.exists() and any(recording.iterdir()):
        raise ValueError(f"{recording} already exists and is not empty; choose a new folder for the recording")
    if args.split_digital_pauses:
        raise ValueError("record takes no --split-digital-pauses; run the pipeline on RECORDING/mixed.wav for it")
    pins.check_weights(args.diarizer)  # fail before the call, not after it
    argv = ["swift", str(RECORDER), "--out", str(recording), *[a for app in args.app for a in ("--app", app)],
            *(["--mic", args.mic] if args.mic else [])]
    # Ctrl-C stops the recorder, which then finishes its files; this process waits for it instead of stopping too.
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        code = subprocess.run(argv, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL)).returncode
    finally:
        signal.signal(signal.SIGINT, previous)
    if code != 0:
        raise StageError(f"the recorder exited with code {code}; see {recording / 'timing.json'}")
    print(f"[record] saved; mixing the two tracks into {recording / 'mixed.wav'}", flush=True)
    args.audio, args.resume = str(mix(recording)), False
    run(args)


def run(args):
    out = Path(args.out).resolve()
    if args.split_digital_pauses and args.asr == "turbo-q4":
        raise ValueError(TURBO_SPLIT_REFUSAL)
    if args.split_digital_pauses and args.asr != "large-v3":
        raise ValueError(f"--split-digital-pauses requires --asr large-v3; it was tested with full Whisper only, "
                         f"not {args.asr} (decision 27)")
    # Checked before any stage runs, so a changed download fails in seconds rather than after ASR.
    weights = None if args.resume and Run(out).done("diarize") else pins.check_weights(args.diarizer)
    audio, out = prepare(args.audio, args.out, args.resume, args.diarizer, weights, args.language, args.asr,
                         args.split_digital_pauses, args.keep_asr_segments)
    record = Run(out)
    plan = [("convert", lambda: convert(audio, out), ["audio.wav"]),
            ("asr", lambda: asr(out, args.language, args.asr, args.split_digital_pauses), ["asr.json"]),
            ("diarize", lambda: diarize(out, args.diarizer), [RAW_DIARIZATION[args.diarizer], "diarization.json"]),
            ("attach", lambda: attach(out, args.keep_asr_segments), ["turns.json", "speakers.json"]),
            ("transcript", lambda: transcript(out), ["transcript.md"])]
    if not args.no_summary:
        plan.append(("summary", lambda: summary(out, replace=record.stages.get("summary", {}).get("status")
                                                != "completed"), ["summary.json", "summary.md"]))
    started = time.monotonic()
    for name, action, outputs in plan:
        if args.resume and record.done(name):
            print(f"[{name}] already completed; kept", flush=True)
            continue
        record.stage(name, action, outputs)
    record.stages["total"] = {"seconds": round(time.monotonic() - started, 2),
                              "note": "this invocation only; stages skipped by --resume add nothing"}
    record.stages["peaks"] = peaks({k: v for k, v in record.stages.items() if k in STAGES})
    write_atomic(record.stages_path, record.stages)
    check = record.stages["peaks"]
    if check["highest_stage"]:
        print(f"peak memory: {check['highest_bytes'] / 10**9:.2f} GB in {check['highest_stage']}, "
              f"{'within' if check['within_limit'] else 'OVER'} the {STAGE_LIMIT_BYTES / 10**9:g} GB stage limit")
    print(f"done: {out / 'transcript.md'}" + ("" if args.no_summary else f" and {out / 'summary.md'}"))


def render(args):
    out = Path(args.out).resolve()
    Run(out).stage("transcript", lambda: transcript(out), ["transcript.md"])
    summary_path = out / "summary.json"
    if summary_path.exists() and read_json(summary_path).get("speakers_sha256") != sha256(out / "speakers.json"):
        print("note: summary.md used earlier speaker names; run `summarize --replace` to update it")


def summarize(args):
    out = Path(args.out).resolve()
    if not args.replace and (out / "summary.md").exists():
        # Refuse before recording the stage, so the existing summary keeps its completed record.
        raise ValueError("summary.md already exists; pass --replace to write a new one")
    Run(out).stage("summary", lambda: summary(out, replace=True), ["summary.json", "summary.md"])


def setup(args):
    selected = list(pins.ASR_MODELS.values()) if args.asr == "all" else [pins.ASR_MODELS[args.asr]]
    names = list(pins.ASR_MODELS) if args.asr == "all" else [args.asr]
    for repo, revision in [*selected, (pins.SUMMARY_REPO, pins.SUMMARY_REVISION)]:
        qwen = any(pins.is_qwen(n) and pins.ASR_MODELS[n] == (repo, revision) for n in names)
        print(f"{repo}@{revision}: {pins.snapshot(repo, revision, pins.QWEN_PATTERNS if qwen else None)}")
    if any(pins.is_qwen(n) for n in names):
        print(f"{'@'.join(pins.QWEN_ALIGNER)}: {pins.snapshot(*pins.QWEN_ALIGNER, pins.QWEN_PATTERNS)}")
    if not pins.FLUIDAUDIO_CLI.exists():
        raise ValueError("build the diarizer first: swift build -c release --product fluidaudiocli")
    with tempfile.TemporaryDirectory() as directory:
        wav, result = Path(directory) / "silence.wav", Path(directory) / "out.json"
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono",
                        "-t", "3", str(wav)], check=True)
        # The first Sortformer run downloads FluidAudio's models.
        subprocess.run([str(pins.FLUIDAUDIO_CLI), "sortformer", str(wav), "--output", str(result)],
                       capture_output=True, check=True)
        if not result.exists():
            raise ValueError("Sortformer could not run; check the network and FluidAudio's model download")
    print(f"Sortformer weights: {pins.check_weights('sortformer')}")
    if not pins.WHO_CLI.exists():
        raise ValueError("build Who first: swift build -c release --product who-diarize")
    models = pins.who_models()
    models.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(pins.WHO_CLI), "-", "-", str(models), "--download"], check=True)
    print(f"Who weights: {pins.check_weights('who')}")
    print("setup complete; `run` now works offline")


def run_options(p):
    """The options `run` and `record` share."""
    p.add_argument("--asr", choices=pins.ASR_MODELS, default="turbo-q4",
                   help="Whisper Large v3 Turbo Q4 (default, decision 28), full Whisper (large-v3) or Qwen3-ASR 0.6B")
    p.add_argument("--split-digital-pauses", action="store_true",
                   help="full Whisper only: split at five seconds of exact zero; keep original timestamps")
    p.add_argument("--language", choices=("zh", "en"), default="zh",
                   help="spoken language: Mandarin (default; also for Mandarin with English terms) or English")
    p.add_argument("--keep-asr-segments", action="store_true",
                   help="keep a timestamped transcript and recap input line at each ASR segment boundary")
    p.add_argument("--no-summary", action="store_true", help="stop after the transcript")
    p.add_argument("--diarizer", choices=sorted(DIARIZERS), default="who",
                   help="who (default, decision 27) or sortformer: much slower; use it when Who shows fewer "
                        "speakers than spoke")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("setup", help="download pinned models")
    # Who's weights are always downloaded now that Who is the default; the flag stays so older commands still work.
    p.add_argument("--who", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--asr", choices=[*pins.ASR_MODELS, "all"], default="turbo-q4", help="ASR snapshots to cache")
    p.set_defaults(func=setup)
    p = commands.add_parser("run", help="run every stage")
    p.add_argument("audio")
    p.add_argument("out", help="a new folder outside the Git checkout")
    p.add_argument("--resume", action="store_true", help="continue a failed or partial run in OUT")
    run_options(p)
    p.set_defaults(func=run)
    p = commands.add_parser("record", help="record a call until Ctrl-C, then run every stage on it")
    p.add_argument("recording", help="a new folder outside the Git checkout for the recorder's files")
    p.add_argument("out", help="a new folder outside the Git checkout")
    p.add_argument("--app", action="append", default=[],
                   help="record system audio only from apps whose name contains this (repeatable)")
    p.add_argument("--mic", help="record the input device whose name contains this")
    run_options(p)
    p.set_defaults(func=record)
    p = commands.add_parser("render", help="rebuild transcript.md from speakers.json")
    p.add_argument("out")
    p.set_defaults(func=render)
    p = commands.add_parser("summarize", help="rerun the recap")
    p.add_argument("out")
    p.add_argument("--replace", action="store_true", help="replace an existing summary.md")
    p.set_defaults(func=summarize)
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (StageError, ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"error: {error}", file=sys.stderr)
        if getattr(args, "out", None):
            print(f"completed outputs are kept in {args.out}; see stages.json and logs/", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
