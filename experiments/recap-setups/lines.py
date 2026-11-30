"""Transcript lines for the recap, rebuilt from a pipeline output folder's saved stages.

Copied from the pipeline (experiments/pipelines/whisper-sortformer/pipeline.py) so this folder stands alone;
tests/experiments/test_recap_setups.py checks that they still give the pipeline's result. `split_long` is this
experiment's own: the `split-lines` candidate of step 1.
"""
import re

MAX_GAP_SECONDS = 1.0
UNASSIGNED = "__unassigned__"
CHUNK_CHARACTERS = 6000
SPLIT_CHARACTERS = 200  # split-lines: lines with more text than this are split at sentence ends
SENTENCE_END = re.compile(r"(?<=[。！？!?；;])|(?<=\.)(?=\s)")


def clean(text):
    return re.sub(r"<\|[^|]*\|>", "", text)


def label_at(segments, start, end):
    best, overlap = None, 0.0
    for segment in segments:
        amount = min(end, segment["end_seconds"]) - max(start, segment["start_seconds"])
        if amount > overlap:
            best, overlap = segment["speaker_id"], amount
    if best is None and segments:
        middle = (start + end) / 2
        distance, best = min((min(abs(middle - s["start_seconds"]), abs(middle - s["end_seconds"])), s["speaker_id"])
                             for s in segments)
        if distance > 1:
            best = None
    return best


def words(asr):
    for index, segment in enumerate(asr["segments"]):
        items = segment.get("words")
        if not items:
            if clean(segment.get("text", "")).strip():
                raise ValueError(f"transcript segment {index} has text but no word timestamps")
            continue
        for word in items:
            start, end = float(word["start"]), float(word["end"])
            if end < start:
                raise ValueError(f"transcript segment {index} has a word that ends before it starts")
            text = clean(word["word"])
            if text.strip():
                yield index, start, end, text


def attach(asr, segments, max_gap=MAX_GAP_SECONDS, *, keep_segments=False):
    output, waiting = [], []
    for index, start, end, text in words(asr):
        if end == start:
            if output and not waiting and start - output[-1]["end_seconds"] <= max_gap:
                output[-1]["text"] += text
            else:
                waiting.append((start, text))
            continue
        if waiting:
            text = "".join(t for _, t in waiting) + text
            start = min(start, waiting[0][0])
            waiting = []
        label = label_at(segments, start, end) or UNASSIGNED
        if (output and output[-1]["speaker_id"] == label and start - output[-1]["end_seconds"] <= max_gap
                and (not keep_segments or output[-1].get("asr_segment") == index)):
            output[-1]["end_seconds"] = max(output[-1]["end_seconds"], end)
            output[-1]["text"] += text
        else:
            output.append({"speaker_id": label, "start_seconds": start, "end_seconds": end, "text": text})
            if keep_segments:
                output[-1]["asr_segment"] = index
    if waiting:
        start, text = waiting[0][0], "".join(t for _, t in waiting)
        output.append({"speaker_id": label_at(segments, start, start + 0.01) or UNASSIGNED,
                       "start_seconds": start, "end_seconds": start, "text": text})
    for turn in output:
        turn["text"] = turn["text"].strip()
    return output


def named_turns(turns, labels, convert=lambda text: text, max_gap=MAX_GAP_SECONDS):
    output = []
    previous_segment = None
    for turn in turns:
        name = labels[turn["speaker_id"]].strip()
        text = convert(turn["text"])
        if (output and output[-1]["speaker"] == name and turn["start_seconds"] - output[-1]["end_seconds"] <= max_gap
                and turn.get("asr_segment") == previous_segment):
            output[-1]["end_seconds"] = max(output[-1]["end_seconds"], turn["end_seconds"])
            output[-1]["text"] += ("" if _joins(output[-1]["text"], text) else " ") + text
        else:
            output.append({"speaker": name, "start_seconds": turn["start_seconds"],
                           "end_seconds": turn["end_seconds"], "text": text})
        previous_segment = turn.get("asr_segment")
    return output


def _joins(left, right):
    return not (left[-1:].isascii() and left[-1:].isalnum() and right[:1].isascii() and right[:1].isalnum())


def stamp(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def transcript_lines(turns):
    return [f"[{stamp(t['start_seconds'])}] {t['speaker']}: {t['text']}" for t in turns]


def chunks(lines, size=CHUNK_CHARACTERS):
    output, current, length = [], [], 0
    for line in lines:
        if current and length + len(line) > size:
            output.append(current)
            current, length = [], 0
        current.append(line)
        length += len(line) + 1
    if current:
        output.append(current)
    return output


def split_long(turns, size=SPLIT_CHARACTERS):
    """Split each turn whose text is longer than `size` at sentence ends, packing sentences into pieces of at most
    `size` characters (a single longer sentence stays whole). A piece starts at the turn's start plus the turn's
    duration times the share of the text before it, since a saved turn has no time for each sentence."""
    output = []
    for turn in turns:
        text = turn["text"]
        if len(text) <= size:
            output.append(dict(turn))
            continue
        sentences = [s for s in SENTENCE_END.split(text) if s]
        pieces = []
        for sentence in sentences:
            if pieces and len(pieces[-1]) + len(sentence) <= size:
                pieces[-1] += sentence
            else:
                pieces.append(sentence)
        before, duration = 0, turn["end_seconds"] - turn["start_seconds"]
        for piece in pieces:
            start = turn["start_seconds"] + duration * before / len(text)
            before += len(piece)
            end = turn["start_seconds"] + duration * before / len(text)
            if piece.strip():
                output.append({**turn, "start_seconds": start, "end_seconds": end, "text": piece.strip()})
    return output
