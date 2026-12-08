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
    punctuation back on the word before it, as Whisper's words carry theirs (a mark before the first word goes on that
    word). A chunk the aligner gave no words keeps its text as one word over the chunk, marked `"aligned": false`,
    rather than failing the transcript stage. Changes `segments` in place and returns it.

    The words are matched against all the chunks' text in order, not chunk by chunk: a word timed just before its
    chunk's start sits in the chunk before (qwen_report goes by start time), so a word is looked for in its own chunk
    and the next. Matching ignores case and width (NFKC), and a word that matches nowhere is skipped, so the marks
    around it go on the nearest words that did match."""
    import unicodedata

    def mark(character):
        return unicodedata.category(character).startswith("P")

    def marks(piece):
        return "".join(c for c in piece if mark(c))

    def fold(character):
        return unicodedata.normalize("NFKC", character).casefold()

    text, ends, entries = "", [], []  # entries: (word, chunk index, its span in text if already placed)
    for index, segment in enumerate(segments):
        start = len(text)
        text += segment["text"]
        ends.append(len(text))
        if segment["words"]:
            entries.extend((item, index, None) for item in segment["words"])
        elif segment["text"].strip():
            segment["words"] = [{"word": word(segment["text"].strip()), "start": segment["start"],
                                 "end": segment["end"]}]
            segment["aligned"] = False
            entries.append((segment["words"][0], index, (start, len(text))))
    # Fold each character on its own, so a match in the folded text maps back to a span of the original.
    folded, origin, at = "", [], []
    for position, character in enumerate(text):
        at.append(len(folded))
        piece = fold(character)
        folded += piece
        origin.extend([position] * len(piece))
    at.append(len(folded))
    cursor, last = 0, None
    for item, index, span in entries:
        if span is None:
            bare = "".join(fold(c) for c in item["word"].strip())
            limit = at[ends[min(index + 1, len(ends) - 1)]]
            found = folded.find(bare, at[cursor], limit) if bare else -1
            if found < 0:
                continue
            span = (origin[found], origin[found + len(bare) - 1] + 1)
        between = marks(text[cursor:span[0]])
        if last is not None:
            last["word"] += between
        elif between:
            space = item["word"][:len(item["word"]) - len(item["word"].lstrip())]
            item["word"] = space + between + item["word"].lstrip()
        cursor, last = max(cursor, span[1]), item
    if last is not None:
        last["word"] += marks(text[cursor:])
    return segments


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
    punctuated(report["segments"])
    return {"model": repo, "model_revision": revision, "aligner": "@".join(QWEN_ALIGNER),
            "elapsed_seconds": time.time() - started, **report}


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
        record = qwen(samples, model, language)
        record.update(language=language, settings={**QWEN_SETTINGS, "language": QWEN_LANGUAGES[language],
                                                  "digital_pauses": pause_mode},
                      spans_samples=spans, mlx_peak_bytes=mlx_peak_bytes(), mlx_cache_limit_bytes=cache_limit)
        with open(out, "w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=1)
        return
    import mlx_whisper
    from scipy.io import wavfile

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
    with open(out, "w", encoding="utf-8") as handle:
        json.dump({"model": repo, "model_revision": revision, "language": language, "settings": settings,
                   "spans_samples": spans, "elapsed_seconds": time.time() - started, "mlx_peak_bytes": mlx_peak_bytes(),
                   "mlx_cache_limit_bytes": cache_limit, "text": " ".join(texts), "segments": segments},
                  handle, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:])
