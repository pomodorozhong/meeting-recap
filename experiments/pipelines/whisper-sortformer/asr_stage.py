"""ASR stage: Whisper Large v3 through MLX, explicit spoken language, word timestamps, WhisperKit-shaped JSON.
Qwen3-ASR (#136) runs through mlx-qwen3-asr with its forced aligner instead, and writes the same shape.

Runs in its own process so the model's memory is released before the next stage.
"""
import json
import sys
import time
import warnings

from pins import ASR_MODELS, QWEN_ALIGNER, QWEN_PATTERNS, is_qwen, limit_mlx_cache, mlx_peak_bytes, snapshot

# Copied from experiments/qwen3-asr/run.py (tests/pipelines checks the copies match).
QWEN_LANGUAGES = {"zh": "Chinese", "en": "English"}
QWEN_SETTINGS = {"dtype": "float16", "context": "", "decoding": "greedy (the package's only mode)",
                 "chunking": "the package's own, about 30 s at low-energy points",
                 "max_new_tokens": "the package's duration-aware cap"}


def read_samples(wav):
    from scipy.io import wavfile

    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=r"Chunk \(non-data\) not understood", category=wavfile.WavFileWarning)
        return wavfile.read(wav, mmap=True)


def digital_silence(samples):
    """Inspect the converted float WAV without rounding away very quiet samples."""
    return bool(samples.size) and all(not samples[i:i + 65536].any() for i in range(0, len(samples), 65536))


def speech_spans(samples, rate):
    """Half-open spans around nonzero samples, splitting only at five full seconds of digital zero."""
    import numpy as np

    minimum, pad = 5 * rate, rate // 4
    first = last = None
    groups = []
    for pos in range(0, len(samples), 65536):
        indices = np.flatnonzero(samples[pos:pos + 65536]) + pos
        if not indices.size:
            continue
        for run in np.split(indices, np.flatnonzero(np.diff(indices) > minimum) + 1):
            a, b = int(run[0]), int(run[-1])
            if first is None or a - last > minimum:
                if first is not None:
                    groups.append((first, last + 1))
                first = a
            last = b
    if first is not None:
        groups.append((first, last + 1))
    return [(0 if a < minimum else a - pad, len(samples) if len(samples) - b < minimum else b + pad)
            for a, b in groups]


MEL_BLOCK_FRAMES = 30000  # five minutes of 10 ms frames


def log_mel_blocks(path, n_mels=80, padding=0, block_frames=MEL_BLOCK_FRAMES):
    """mlx_whisper's log_mel_spectrogram of an audio file, computed a few minutes of frames at a time. The library
    takes the STFT of the whole recording at once, which held about 4.5 GB more than the model on a 154-minute call
    and put Turbo's stage over 5 GB on calls over about 100 minutes. This reads the same 16-bit samples its
    load_audio decodes with ffmpeg (from a temporary file, memory-mapped, rather than a pipe) and repeats its steps
    block by block (reflect padding, frames of 400 every 160, Hann window, rfft, power, mel filters, log10), then its
    clamp to 8 below the whole spectrogram's maximum, so the result is the library's, bit for bit (tested)."""
    import os
    import subprocess
    import tempfile

    import mlx.core as mx
    import numpy as np
    from mlx_whisper.audio import HOP_LENGTH, N_FFT, SAMPLE_RATE, hanning, mel_filters

    with tempfile.TemporaryDirectory() as tmp:
        raw = os.path.join(tmp, "audio.s16le")
        try:
            subprocess.run(["ffmpeg", "-nostdin", "-i", str(path), "-threads", "0", "-f", "s16le", "-ac", "1",
                            "-acodec", "pcm_s16le", "-ar", str(SAMPLE_RATE), "-y", raw], capture_output=True, check=True)
        except subprocess.CalledProcessError as error:  # as the library does, so the log says why
            raise RuntimeError(f"Failed to load audio: {error.stderr.decode()}") from error
        size = os.path.getsize(raw) // 2
        audio = np.memmap(raw, dtype=np.int16, mode="r", shape=(size,)) if size else np.zeros(0, np.int16)
        edge = N_FFT // 2
        padded = size + padding  # the library pads zeros on the right, then reflects 200 samples at each end
        frames = (padded + 2 * edge - N_FFT + HOP_LENGTH) // HOP_LENGTH - 1  # it drops the last frame
        window, filters = hanning(N_FFT), mel_filters(n_mels)

        def samples(first, last):
            """Samples first to last of the reflect-padded recording, as the float32 the library computes."""
            index = np.arange(first, last) - edge
            index = np.where(index < 0, -index, index)
            index = np.where(index >= padded, 2 * (padded - 1) - index, index)
            values = np.zeros(len(index), np.int16)
            inside = index < size
            values[inside] = audio[index[inside]]
            return mx.array(values).astype(mx.float32) / 32768.0

        blocks, peak = [], None
        for start in range(0, frames, block_frames):
            count = min(block_frames, frames - start)
            x = samples(start * HOP_LENGTH, (start + count - 1) * HOP_LENGTH + N_FFT)
            x = mx.as_strided(x, shape=[count, N_FFT], strides=[HOP_LENGTH, 1])
            power = mx.fft.rfft(x * window).abs().square()
            # MLX's matrix product rounds differently on some row counts (a 7-row block, a 511-row one), so every
            # product gets a full block of rows, and the zero rows are dropped.
            power = mx.pad(power, [(0, block_frames - count), (0, 0)])
            block = mx.maximum((power @ filters.T)[:count], 1e-10).log10()
            mx.eval(block)
            top = block.max()
            peak = top if peak is None else mx.maximum(peak, top)
            blocks.append(block)
        del audio
    log_spec = mx.concatenate(blocks)
    del blocks
    return (mx.maximum(log_spec, peak - 8.0) + 4.0) / 4.0


def word(text):
    """The aligner drops punctuation and spaces; give Latin words Whisper's leading space so attached text reads."""
    return " " + text if text[:1].isascii() and text[:1].isalnum() else text


def qwen_report(result, language):
    """Copied from experiments/qwen3-asr/run.py's report(): the text, and one segment per chunk holding the aligned
    words that start inside it, in the Whisper stage's shape."""
    chunks = result.chunks or []
    words = sorted(result.segments or [], key=lambda w: (w["start"], w["end"]))
    segments = []
    for index, chunk in enumerate(chunks):
        end = chunks[index + 1]["start"] if index + 1 < len(chunks) else float("inf")
        inside = [w for w in words if chunk["start"] <= w["start"] < end or (index == 0 and w["start"] < chunk["start"])]
        segments.append({"start": round(chunk["start"], 3), "end": round(chunk["end"], 3), "text": chunk["text"],
                         "language": chunk["language"], "finish_reason": chunk["finish_reason"],
                         "truncated": chunk["truncated"], "generated_tokens": chunk["generated_tokens"],
                         "max_new_tokens": chunk["max_new_tokens"],
                         "words": [{"word": word(w["text"]), "start": round(w["start"], 3),
                                    "end": round(w["end"], 3)} for w in inside]})
    joiner = " " if language == "en" else ""
    return {"text": joiner.join(c["text"].strip() for c in chunks) if chunks else result.text,
            "detected_language": result.language, "segments": segments}


def punctuated(segments):
    """The transcript is built from the words alone, and the aligner drops punctuation, so put each chunk's
    punctuation back on the words, as Whisper's words carry theirs: a mark between two words goes on the word before
    it (a mark before the first word goes on that word), and a mark inside a word, as in "don't" or "3.5", stays in it
    (that word then takes the chunk's spelling). A chunk the aligner gave no words keeps its text as one word over the
    chunk, marked `"aligned": false`, rather than failing the transcript stage. Changes `segments` in place and
    returns it.

    The words are matched against all the chunks' text in order, ignoring marks, case and width (NFKC). A word timed
    just before its chunk's start sits in the chunk before (qwen_report goes by start time), so a word may also be
    found in the next chunk, but only once nothing but marks and spaces is left of its own; otherwise a word the
    aligner spelled differently could jump ahead and strand the rest of its chunk. A word that matches nowhere keeps
    its place among the words, and the marks after the text it stands for go on it: "A b, c." with b aligned as x
    reads "A x, c.". A letter or digit word gets Whisper's leading space where the chunk's text has a space before it
    or it starts a chunk; a wide (CJK) one never does."""
    import unicodedata

    def mark(character):
        return unicodedata.category(character).startswith("P")

    def marks(piece):
        return "".join(c for c in piece if mark(c))

    def fold(character):
        return "" if mark(character) else unicodedata.normalize("NFKC", character).casefold()

    def bare(item):
        return "".join(fold(c) for c in item["word"].strip())

    text, starts, ends, entries = "", [], [], []  # entries: (word, chunk index, its span in text if the chunk's own)
    for index, segment in enumerate(segments):
        starts.append(len(text))
        text += segment["text"]
        ends.append(len(text))
        segment["words"] = [item for item in segment["words"] if bare(item)]  # a mark-only word: its mark is placed
        if segment["words"]:
            entries.extend((item, index, None) for item in segment["words"])
        elif segment["text"].strip():
            segment["words"] = [{"word": segment["text"].strip(), "start": segment["start"], "end": segment["end"]}]
            segment["aligned"] = False
            entries.append((segment["words"][0], index, (starts[-1], len(text))))
    # Fold each character on its own, so a match in the folded text maps back to a span of the original.
    folded, origin, at = "", [], []
    for position, character in enumerate(text):
        at.append(len(folded))
        piece = fold(character)
        folded += piece
        origin.extend([position] * len(piece))
    at.append(len(folded))

    def spaced(first, gap_start, gap_end):
        if not first.isalnum() or unicodedata.east_asian_width(first) in ("W", "F"):
            return False
        return (any(c.isspace() for c in text[gap_start:gap_end])
                or any(gap_start <= start <= gap_end for start in starts))

    def place(gap, last, skipped):
        """Hand out the marks in `gap`, the text between two placed words. Words skipped in between (`skipped`) own
        the gap's letters, so the marks from its first letter or digit on go on the last of them, and the marks
        before it on `last`. Returns the marks for `last`."""
        letters = [i for i, c in enumerate(gap) if c.isalnum()]
        if not skipped or not letters:
            return marks(gap)
        tail = marks(gap[letters[0]:])
        skipped[-1]["word"] += tail
        head = marks(gap[:letters[0]])
        if last is None and head:  # nothing before to take it: open the first skipped word, after its space
            first = skipped[0]["word"]
            space = first[:len(first) - len(first.lstrip())]
            skipped[0]["word"] = space + head + first.lstrip()
            head = ""
        return head

    cursor, last, skipped = 0, None, []
    for item, index, span in entries:
        if span is None:
            own = not any(c.isalnum() for c in text[cursor:ends[index]])
            limit = at[ends[min(index + 1, len(ends) - 1)] if own else max(ends[index], cursor)]
            needle = bare(item)
            found = folded.find(needle, at[cursor], limit)
            if found < 0:
                skipped.append(item)
                continue
            span = (origin[found], origin[found + len(needle) - 1] + 1)
            core = text[span[0]:span[1]] if marks(text[span[0]:span[1]]) else item["word"].strip()
        else:  # an unaligned chunk: what is left of its text after the words already placed
            span = (max(cursor, span[0]), span[1])
            core = text[span[0]:span[1]].strip()
            if not core:
                segments[index]["words"] = []
                cursor = max(cursor, span[1])
                continue
            span = (text.index(core, span[0]), span[1])
        between = place(text[cursor:span[0]], last, skipped)
        space = " " if spaced(core[0], cursor, span[0]) else ""
        if last is not None:
            last["word"] += between
            item["word"] = space + core
        else:
            item["word"] = space + between + core
        cursor, last, skipped = max(cursor, span[1]), item, []
    rest = place(text[cursor:], last, skipped)
    if last is not None:
        last["word"] += rest
    return segments


def whole_chunk(result, seconds):
    """One segment over the whole recording for a result with text but no chunks, holding every aligned word, so the
    transcript isn't left empty (punctuated turns it into one word if the aligner gave none)."""
    words = sorted(result.segments or [], key=lambda w: (w["start"], w["end"]))
    return {"start": 0.0, "end": round(seconds, 3), "text": result.text, "language": result.language,
            "finish_reason": None, "truncated": None, "generated_tokens": None, "max_new_tokens": None,
            "words": [{"word": word(w["text"]), "start": round(w["start"], 3), "end": round(w["end"], 3)}
                      for w in words]}


def qwen(samples, model, language):
    """Qwen3-ASR with its aligner on the whole recording, the spoken language declared (no language detection: on a
    real call it once took Mandarin for Japanese). Returns the asr.json fields after the model's."""
    import numpy as np
    from mlx_qwen3_asr import ForcedAligner, transcribe

    repo, revision = ASR_MODELS[model]
    path = snapshot(repo, revision, QWEN_PATTERNS)
    aligner = ForcedAligner(snapshot(*QWEN_ALIGNER, QWEN_PATTERNS))
    started = time.time()
    result = transcribe(np.asarray(samples, dtype=np.float32), model=path, forced_aligner=aligner,
                        return_timestamps=True, return_chunks=True, language=QWEN_LANGUAGES[language])
    report = qwen_report(result, language)
    if not report["segments"] and (result.text or "").strip():
        report["segments"] = [whole_chunk(result, len(samples) / 16000)]
    punctuated(report["segments"])
    return {"model": repo, "model_revision": revision, "aligner": "@".join(QWEN_ALIGNER),
            "elapsed_seconds": time.time() - started, **report}, path


# The language check (#53): after the transcript is written, the recognizer names the spoken language of a few
# windows of speech, and the stage warns when most of them name the other language the pipeline offers. It reads only
# the audio, so the transcript is the same with or without it.
CHECK_WINDOWS = 5
CHECK_SECONDS = 30
OTHER_LANGUAGE = {"zh": "en", "en": "zh"}
LANGUAGE_NAMES = {"zh": "Mandarin", "en": "English"}


def check_windows(spans, rate, count=CHECK_WINDOWS, seconds=CHECK_SECONDS):
    """Up to `count` windows of `seconds` (half-open sample ranges), spread evenly over the speech spans, each inside
    one span, so none falls in a long digital pause. Fewer when there is less speech; a span shorter than a window is
    used whole."""
    window = seconds * rate
    total = sum(b - a for a, b in spans)
    if not total:
        return []
    windows, number = [], max(1, min(count, total // window))
    for index in range(number):
        position = (index + 0.5) * total / number
        for a, b in spans:
            if position < b - a:
                start = min(max(a, a + int(position) - window // 2), max(a, b - window))
                windows.append((start, min(b, start + window)))
                break
            position -= b - a
    return windows


def as_float(samples):
    import numpy as np

    if np.issubdtype(samples.dtype, np.integer):
        return np.asarray(samples, dtype=np.float32) / float(np.iinfo(samples.dtype).max + 1)
    return np.asarray(samples, dtype=np.float32)


def whisper_languages(samples, windows, path):
    """Whisper's language for each window, between Mandarin and English only (the choices `--language` offers), with
    both probabilities. Reuses the model mlx_whisper.transcribe loaded, or loads it."""
    import importlib

    import mlx.core as mx
    from mlx_whisper.audio import N_FRAMES, log_mel_spectrogram, pad_or_trim

    # the module, not the package's function of the same name
    model = importlib.import_module("mlx_whisper.transcribe").ModelHolder.get_model(path, mx.float16)
    found = []
    for first, last in windows:
        mel = log_mel_spectrogram(as_float(samples[first:last]), n_mels=model.dims.n_mels)
        _, probs = model.detect_language(pad_or_trim(mel, N_FRAMES, axis=-2).astype(mx.float16))
        top = max(probs, key=probs.get)
        found.append({"start_samples": first, "end_samples": last, "zh": round(probs["zh"], 4),
                      "en": round(probs["en"], 4), "top": top,
                      "detected": "zh" if probs["zh"] >= probs["en"] else "en"})
    return found


def qwen_languages(samples, windows, path):
    """Qwen3-ASR's language for each window, transcribed with no language given; one it names other than Mandarin or
    English counts for neither."""
    from mlx_qwen3_asr import transcribe

    names = {name: code for code, name in QWEN_LANGUAGES.items()}
    found = []
    for first, last in windows:
        named = transcribe(as_float(samples[first:last]), model=path).language
        found.append({"start_samples": first, "end_samples": last, "top": named, "detected": names.get(named)})
    return found


def verdict(windows, language):
    """The check's record: the windows, the language most of them name, and a warning when that is the other one."""
    votes = [w["detected"] for w in windows if w["detected"] in OTHER_LANGUAGE]
    other = OTHER_LANGUAGE[language]
    against = sum(vote == other for vote in votes)
    detected = other if against * 2 > len(votes) else language if (len(votes) - against) * 2 > len(votes) else None
    warning = None
    if votes and detected == other:
        warning = (f"the recording sounds like {LANGUAGE_NAMES[other]} ({against} of {len(votes)} windows), but "
                   f"--language {language} was given; if it is {LANGUAGE_NAMES[other]}, rerun with --language {other}")
    return {"language": language, "detected": detected, "windows": windows, "warning": warning}


def language_check(samples, rate, language, model, path):
    """Check the declared language against the recognizer's own detection; never fails the stage."""
    try:
        windows = check_windows(speech_spans(samples, rate), rate)
        found = (qwen_languages if is_qwen(model) else whisper_languages)(samples, windows, path)
        return verdict(found, language)
    except Exception as error:  # the transcript is already written; a failed check must not lose it
        return {"language": language, "detected": None, "windows": [], "warning": None,
                "error": f"{type(error).__name__}: {error}"}


def main(wav, out, language="zh", model="large-v3", pause_mode="whole"):
    from pathlib import Path
    import tempfile

    if pause_mode not in ("whole", "split"):
        raise ValueError("pause_mode must be 'whole' or 'split'")
    if pause_mode == "split" and model != "large-v3":
        raise ValueError("digital pause splitting is available for full Whisper only (decision 27)")
    rate, samples = read_samples(wav)
    if not samples.size:
        raise ValueError("the recording contains no samples")
    if samples.ndim != 1 or rate != 16000:
        raise ValueError("ASR stage expects the pipeline's converted 16 kHz mono WAV")
    whole = [(0, len(samples))]
    if pause_mode == "split":
        spans = speech_spans(samples, rate)
    else:
        spans = [] if digital_silence(samples) else whole
    settings = {"word_timestamps": True, "condition_on_previous_text": False, "digital_pauses": pause_mode}
    if not spans:
        with open(out, "w", encoding="utf-8") as handle:
            json.dump({"model": None, "language": language, "skipped": "digital_silence", "settings": settings,
                       "mlx_peak_bytes": 0, "text": "", "segments": []}, handle)
        return
    cache_limit = limit_mlx_cache()
    if is_qwen(model):
        record, path = qwen(samples, model, language)
        record["language_check"] = language_check(samples, rate, language, model, path)
        record.update(language=language, settings={**QWEN_SETTINGS, "language": QWEN_LANGUAGES[language],
                                                  "digital_pauses": pause_mode},
                      spans_samples=spans, mlx_peak_bytes=mlx_peak_bytes(), mlx_cache_limit_bytes=cache_limit)
        with open(out, "w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=1)
        return
    import mlx_whisper
    from scipy.io import wavfile

    library = sys.modules.get("mlx_whisper.transcribe")
    if library is not None:  # the spectrogram in blocks, so the stage's peak doesn't grow with the call's length
        library.log_mel_spectrogram = log_mel_blocks

    repo, revision = ASR_MODELS[model]
    path = snapshot(repo, revision)
    started = time.time()
    texts, segments = [], []
    with tempfile.TemporaryDirectory() as tmp:
        for first, last in spans:
            source = wav
            if spans != whole:
                source = str(Path(tmp) / "chunk.wav")
                wavfile.write(source, rate, samples[first:last])
            result = mlx_whisper.transcribe(source, path_or_hf_repo=path, language=language, task="transcribe",
                                            word_timestamps=True, condition_on_previous_text=False)
            texts.append(result["text"])
            offset = first / rate
            segments.extend({"start": s["start"] + offset, "end": s["end"] + offset, "text": s["text"],
                             "words": [{"word": w["word"], "start": w["start"] + offset, "end": w["end"] + offset}
                                       for w in s.get("words", [])]} for s in result["segments"])
    elapsed = time.time() - started
    check = language_check(samples, rate, language, model, path)
    with open(out, "w", encoding="utf-8") as handle:
        json.dump({"model": repo, "model_revision": revision, "language": language, "settings": settings,
                   "spans_samples": spans, "elapsed_seconds": elapsed, "mlx_peak_bytes": mlx_peak_bytes(),
                   "mlx_cache_limit_bytes": cache_limit, "language_check": check, "text": " ".join(texts),
                   "segments": segments}, handle, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:])
