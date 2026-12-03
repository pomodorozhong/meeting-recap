"""Step 1 of the recap setup search: recap every input under one candidate fix for the cut-off and the loop.

Plan: docs/experiments/2026-12-01-recap-setups-by-budget.md (step 1). The recap model is Qwen3.5 9B, pinned as in
the pipeline, with thinking off and greedy decoding; only the fix changes between runs. --model picks one of the
other pinned candidates instead (still thinking off and greedy), to check a fix on them; give each model its own OUT.

    uv run --project experiments/recap-setups experiments/recap-setups/run.py REAL AUDIO8 OUT --fix NAME [--model M]

REAL is the folder of the 16 saved real-call pipeline outputs (one <call>/ folder each, with turns.json,
speakers.json, lines.json, asr.json and diarization.json), kept outside the repository. AUDIO8 is the Audio8
reruns' output folder; the three english-audit cells where Turbo's recap looped (#115) are read from it. NAME is
"baseline" (today's recap) or one or more of FIXES joined by "+", in the order FIXES lists them.

For each input the script rebuilds the transcript lines from turns.json and speakers.json the way the pipeline does,
applies the fix's line changes, and writes OUT/<input>/<fix>/{lines.json,notes.json,summary.md,run.json}. Real
calls are named real-01, real-02, ... (never by their folder names, which may name the call), and
OUT/real-inputs.json records which folder each number is. With no
line change, the rebuilt lines must equal the ones the earlier recap read (a real call's lines.json from the 16-call
pass, a cell's .summary-input.json from the Audio8 reruns), so every fix starts from the same transcript. A fix whose run.json already exists for an input is skipped; --force reruns it,
--todo prints the inputs that would run, and --check-lines rebuilds every input's lines without loading the model.
run.sh runs each fix in its own process, so peak memory is measured per fix.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import time

import lines as transcript

MODEL_REPO = "mlx-community/Qwen3.5-9B-4bit"  # the pipeline's recap model (pins.py)
MODEL_REVISION = "8b2b98c00a6b4d291155e4890773ca8f769aee53"
# name -> (repository, revision, loader): the pipeline's model first, then the plan's other candidates, pinned as in
# experiments/small-recap-models/run.py (the test checks the copies match).
MODELS = {
    "qwen3.5-9b": (MODEL_REPO, MODEL_REVISION, "mlx-lm"),
    "gemma4-e2b": ("lmstudio-community/gemma-4-E2B-it-MLX-4bit", "31512dab743c73974a99795270031a6f85072d94", "mlx-lm"),
    "lfm3-1.7b": ("LiquidAI/LFM3-1.7B-MLX-4bit", "91f34088d6946482cbcae11b85d4657093618c34", "mlx-vlm"),
    "spark-x2.6-4b": ("mlx-community/Spark-X2.6-4B-OptiQ-4bit", "6d83e911abefcbbb9c7c595e6517264f36db03dd", "mlx-lm"),
}
DEFAULT_MODEL = "qwen3.5-9b"
MAX_TOKENS = 4096  # the pipeline's output cap
CAP_TOKENS = 8192  # cap-8k
ITEM_LIMIT = 5  # item-limit: at most this many items per section in each chunk's notes
LOOP_REPEATS = 10  # loop-stop: stop a reply once one evidence timestamp appears this many times in a row
SPLIT_DEPTH = 2  # split-retry: halve an unreadable chunk at most this many times (down to quarters)
SECTIONS = ("topics", "decisions", "action_items", "proposals", "open_questions")

# The three cells of the Audio8 reruns where Turbo's two long english-audit lines made the recap loop (#115).
CELLS = {
    "audio8-pairs-turbo-sortformer": "pairs/english-audit/turbo-sortformer",
    "audio8-pairs-turbo-who": "pairs/english-audit/turbo-who",
    "audio8-collection-turbo-who": "collection/english-audit/fast",
}

# Step 1's candidates, in the order a combined name lists them.
FIXES = {
    "cap-8k": f"output cap of {CAP_TOKENS} tokens instead of {MAX_TOKENS}",
    "code-merge": "chunk notes merged in code (sections joined, repeated items' evidence combined), no merge prompt",
    "item-limit": f"a rule of at most {ITEM_LIMIT} items per section in each chunk",
    "segments": "one transcript line per recognizer segment (the pipeline's --keep-asr-segments)",
    "split-lines": f"lines over {transcript.SPLIT_CHARACTERS} characters split at sentence ends",
    "loop-stop": f"a reply stopped after {LOOP_REPEATS} repeats of one evidence timestamp, its JSON closed after it",
    "split-retry": f"a chunk whose extract reply can't be read is split in half and each half extracted again, "
                   f"down to {2 ** SPLIT_DEPTH} pieces",
    "line-ids": "each transcript line numbered (L1, L2, ...) and cited by its number, which code maps to the line's "
                "timestamp, so a citation can't fall between lines",
    "salvage": "an extract reply that still can't be read (after split-retry, when combined) keeps the items that "
               "can be read on their own; the broken ones are dropped and counted",
}

# Copied from the pipeline (pipeline.py) so this folder stands alone; the test checks the copies still match.
SCHEMA = """{
  "topics": [{"title": "...", "summary": "...", "evidence": ["HH:MM:SS"]}],
  "decisions": [{"text": "...", "evidence": ["HH:MM:SS"]}],
  "action_items": [{"task": "...", "owner": null, "due": null, "evidence": ["HH:MM:SS"]}],
  "proposals": [{"text": "...", "evidence": ["HH:MM:SS"]}],
  "open_questions": [{"text": "...", "evidence": ["HH:MM:SS"]}]
}"""

RULES = """規則：
- 只根據逐字稿內容，不要推測。全部使用繁體中文，英文術語保留原文。
- decisions 只收錄會議中明確同意或拍板的事項；只是提議、建議或尚未定案的放 proposals；沒有答案的問題放 open_questions。
- action_items 的 owner 只有在逐字稿明確指出負責人時才填寫說話者名稱（使用逐字稿中的說話者標籤），否則為 null；due 只有明確提到期限時才填寫原文，否則為 null。
- 每個項目的 evidence 列出支持它的逐字稿行首時間戳（HH:MM:SS），必須是逐字稿中實際出現的時間戳。
- topics 最多 8 個，每個 summary 一到兩句。
- 只輸出一個 JSON 物件，格式如下，不要輸出其他文字："""

# item-limit adds this rule before the last one, in extract prompts only.
ITEM_LIMIT_RULE = f"- 每一類（topics 以外）最多列出 {ITEM_LIMIT} 項，只保留最重要的。\n"
RULES_ITEM_LIMIT = RULES.replace("- 只輸出一個 JSON 物件", ITEM_LIMIT_RULE + "- 只輸出一個 JSON 物件")

# line-ids changes only the evidence rule and the schema's evidence example, in every prompt.
EVIDENCE_RULE = "- 每個項目的 evidence 列出支持它的逐字稿行首時間戳（HH:MM:SS），必須是逐字稿中實際出現的時間戳。"
LINE_ID_RULE = "- 每個項目的 evidence 列出支持它的逐字稿行號（行首的 L 編號，如 L12），必須是逐字稿中實際出現的行號。"
SCHEMA_LINE_IDS = SCHEMA.replace('"HH:MM:SS"', '"L12"')
LINE_ID = re.compile(r"L(\d+)")


def line_ids(rules):
    return rules.replace(EVIDENCE_RULE, LINE_ID_RULE)


def number_lines(lines):
    """line-ids: each line as the model sees it, "L<n> " and the line, numbered from 1 over the whole call."""
    return [f"L{i} {line}" for i, line in enumerate(lines, 1)]


def cited_lines(notes, lines):
    """line-ids: replace each cited line number with that line's timestamp; an unknown number is kept as given, so
    check_evidence drops and counts it."""
    for key in SECTIONS:
        for item in notes[key]:
            mapped = []
            for given in item.get("evidence") or []:
                match = LINE_ID.fullmatch(str(given).strip("[] "))
                number = int(match.group(1)) if match else 0
                mapped.append(lines[number - 1][1:9] if 1 <= number <= len(lines) else given)
            item["evidence"] = mapped
    return notes


def extract_prompt(lines, part=None, parts=None, rules=RULES, schema=SCHEMA):
    where = f"這是會議逐字稿的第 {part}/{parts} 段。" if parts and parts > 1 else "這是一場會議的逐字稿。"
    return (f"{where}請整理出主題、決議、待辦事項、提議與未解決問題。\n\n{rules}\n{schema}\n\n"
            "逐字稿：\n" + "\n".join(lines))


def merge_prompt(notes, rules=RULES, schema=SCHEMA):
    kept = "行號" if schema is SCHEMA_LINE_IDS else "時間戳"
    return ("以下是同一場會議各段逐字稿整理出的 JSON 筆記，依時間順序排列。請合併成一份：合併重複項目並保留所有 evidence " + kept + "，"
            "不要新增筆記中沒有的內容。\n\n" + rules + "\n" + schema + "\n\n筆記：\n"
            + "\n".join(json.dumps(n, ensure_ascii=False) for n in notes))


def parse_notes(text):
    """Read the model's JSON object, tolerating a code fence or text around it."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("summary model returned no JSON object")
    try:
        notes = json.loads(text[start:end + 1])
    except json.JSONDecodeError as error:
        raise ValueError(f"summary model returned invalid JSON: {error}") from None
    if not isinstance(notes, dict):
        raise ValueError("summary model returned JSON that is not an object")
    return {key: [item for item in notes.get(key) or [] if isinstance(item, dict)] for key in SECTIONS}


SECTION_START = re.compile(r'"(' + "|".join(SECTIONS) + r')"\s*:\s*\[')
ITEM_END = re.compile(r"\]?\s*\},?")


def salvage_notes(text):
    """salvage: (notes, items dropped) from a reply json can't read, keeping each item that reads on its own.

    The model writes one item per block: a line that starts with "{" and either ends the item itself or is closed
    by a later "}" line at the same indent. A block that doesn't parse, or is never closed, is dropped and counted.
    Raises ValueError when no section can be found or no item survives."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    marks = list(SECTION_START.finditer(text))
    notes, dropped = {key: [] for key in SECTIONS}, 0
    for i, mark in enumerate(marks):
        rows = text[mark.end():marks[i + 1].start() if i + 1 < len(marks) else len(text)].split("\n")
        j = 0
        while j < len(rows):
            stripped = rows[j].strip()
            if not stripped.startswith("{"):
                j += 1
                continue
            indent = len(rows[j]) - len(rows[j].lstrip())
            if stripped.rstrip(",").endswith("}"):
                end = j
            else:
                end = next((k for k in range(j + 1, len(rows)) if ITEM_END.fullmatch(rows[k].strip())
                            and len(rows[k]) - len(rows[k].lstrip()) == indent), None)
            if end is None:  # cut off before the item closed
                dropped += 1
                break
            try:
                item = json.loads("\n".join(rows[j:end + 1]).strip().rstrip(","))
            except json.JSONDecodeError:
                item = None
            if isinstance(item, dict):
                notes[mark.group(1)].append(item)
            else:
                dropped += 1
            j = end + 1
    if not any(notes.values()):
        raise ValueError("summary model returned no readable item")
    return notes, dropped


def check_evidence(notes, lines):
    """Keep only evidence timestamps that start a transcript line; count what was dropped or left unsupported."""
    known = {line[1:9] for line in lines}
    dropped, unsupported = 0, 0
    for key in SECTIONS:
        for item in notes[key]:
            given = [str(e).strip("[] ") for e in item.get("evidence") or []]
            kept = [e for e in given if e in known]
            dropped += len(given) - len(kept)
            item["evidence"] = sorted(set(kept))
            unsupported += not kept
    return {"evidence_dropped": dropped, "items_without_evidence": unsupported}


def summary_markdown(notes, title="Meeting recap"):
    def cite(item):
        evidence = item.get("evidence") or []
        return f" ({', '.join(evidence)})" if evidence else " (no supporting timestamp)"

    def text(item, key="text"):
        return str(item.get(key) or "").strip()

    lines = [f"# {title}", "",
             "Generated by a local model from the transcript. Check each point against the cited timestamps.", ""]
    lines += ["## Topics", ""]
    lines += [f"- **{text(t, 'title')}**: {text(t, 'summary')}{cite(t)}" for t in notes["topics"]] or ["- None"]
    lines += ["", "## Decisions", ""]
    lines += [f"- {text(d)}{cite(d)}" for d in notes["decisions"]] or ["- None stated"]
    lines += ["", "## Action items", ""]
    lines += [f"- {text(a, 'task')} — owner: {text(a, 'owner') or 'unknown'}; due: {text(a, 'due') or 'unknown'}{cite(a)}"
              for a in notes["action_items"]] or ["- None stated"]
    lines += ["", "## Proposals (not decided)", ""]
    lines += [f"- {text(p)}{cite(p)}" for p in notes["proposals"]] or ["- None"]
    lines += ["", "## Open questions", ""]
    lines += [f"- {text(q)}{cite(q)}" for q in notes["open_questions"]] or ["- None"]
    return "\n".join(lines) + "\n"


# ---- the fixes


def parse_fix(name):
    """The list of fixes a run name stands for; refuses unknown fixes and an order other than FIXES's."""
    if name == "baseline":
        return []
    parts = name.split("+")
    unknown = [p for p in parts if p not in FIXES]
    if unknown:
        raise ValueError(f"unknown fix {', '.join(unknown)}; choose baseline or from {', '.join(FIXES)}")
    canonical = [f for f in FIXES if f in parts]
    if parts != canonical:
        raise ValueError(f"write the fixes once each, in this order: {'+'.join(canonical)}")
    return parts


STAMP = re.compile(r'"(\d\d:\d\d:\d\d|L\d+)"')  # a timestamp, or a line number under line-ids


def loop_start(reply, repeats=LOOP_REPEATS):
    """Where a run of `repeats` identical evidence timestamps in a row begins, or None.

    Only quoted timestamps separated by nothing but commas and white space count as in a row."""
    run, first, previous_end, previous = 0, None, None, None
    for match in STAMP.finditer(reply):
        between = reply[previous_end:match.start()] if previous_end is not None else None
        if previous == match.group(1) and between is not None and re.fullmatch(r"[\s,]*", between):
            run += 1
        else:
            run, first = 1, match
        if run >= repeats:
            return first.end()  # keep the first occurrence of the repeated timestamp
        previous, previous_end = match.group(1), match.end()
    return None


def close_json(text):
    """Close the open strings, arrays and objects at the end of a cut reply, after dropping a trailing comma."""
    stack, quoted, escaped = [], False, False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            stack.append("]" if char == "[" else "}")
        elif char in "]}" and stack:
            stack.pop()
    text = text + ('"' if quoted else "")
    text = re.sub(r"[\s,]*$", "", text)
    return text + "".join(reversed(stack))


def repair_loop(reply, repeats=LOOP_REPEATS):
    """The reply cut where a repeated timestamp starts, with its JSON closed; None when it has no such loop."""
    cut = loop_start(reply, repeats)
    return None if cut is None else close_json(reply[:cut])


def item_key(section, item):
    fields = ("title", "summary") if section == "topics" else ("task",) if section == "action_items" else ("text",)
    return tuple(" ".join(str(item.get(f) or "").split()) for f in fields)


def code_merge(notes):
    """Join every chunk's sections in order; an item repeated word for word keeps its first place, with every
    chunk's evidence for it."""
    merged = {key: [] for key in SECTIONS}
    for part in notes:
        for key in SECTIONS:
            for item in part[key]:
                same = next((m for m in merged[key] if item_key(key, m) == item_key(key, item)), None)
                if same is None:
                    merged[key].append(dict(item, evidence=list(item.get("evidence") or [])))
                else:
                    same["evidence"] = list(dict.fromkeys(same["evidence"] + list(item.get("evidence") or [])))
    return merged


# ---- inputs


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# The lines each kind of input's earlier recap read: the 16-call pass saved lines.json, and the pipeline keeps the
# summary stage's input as .summary-input.json.
SAVED_LINES = {"real": "lines.json", "audio8": ".summary-input.json"}


def find_inputs(real, audio8):
    """name -> (kind, folder) for every real call in REAL and the looped Audio8 cells in AUDIO8.

    A real call's folder name may name the call, so it is never used as the input's name: the calls are numbered
    real-01, real-02, ... in the order of their folder names, and OUT/real-inputs.json keeps which is which."""
    found = {}
    folders = sorted(p for p in Path(real).iterdir() if (p / "turns.json").is_file())
    for number, folder in enumerate(folders, 1):
        found[f"real-{number:02d}"] = ("real", folder)
    for name, relative in CELLS.items():
        found[name] = ("audio8", Path(audio8) / relative)
    for name, (kind, folder) in found.items():
        needed = ["turns.json", "speakers.json", "asr.json", "diarization.json", SAVED_LINES[kind]]
        missing = [f for f in needed if not (folder / f).is_file()]
        if missing:
            raise ValueError(f"{name}: no {', '.join(missing)} in its folder")
    if not any(kind == "real" for kind, _ in found.values()):
        raise ValueError(f"no real-call folders with turns.json in {real}")
    return found


def build_lines(kind, folder, fixes, convert):
    """The transcript lines the recap reads for one input under one fix."""
    turns = read_json(folder / "turns.json")
    if "segments" in fixes and not all("asr_segment" in t for t in turns):
        turns = transcript.attach(read_json(folder / "asr.json"), read_json(folder / "diarization.json"),
                                  keep_segments=True)
    labels = read_json(folder / "speakers.json")["labels"]
    missing = sorted({t["speaker_id"] for t in turns} - set(labels))
    if missing:
        raise ValueError(f"{folder.name}: speakers.json has no name for {', '.join(missing)}")
    named = transcript.named_turns(turns, labels, convert)
    if "split-lines" in fixes:
        named = transcript.split_long(named)
    result = transcript.transcript_lines(named)
    if not ({"segments", "split-lines"} & set(fixes)) and result != read_json(folder / SAVED_LINES[kind]):
        raise ValueError(f"{folder.name}: lines rebuilt from turns.json differ from its saved {SAVED_LINES[kind]}")
    return result


REAL_INPUTS = "real-inputs.json"


def check_real_inputs(out, found, write):
    """Keep OUT/real-inputs.json, which real call each real-NN is. Refuses a REAL whose calls differ from the ones
    OUT was started with, since the numbers would then point at other calls. Writes the file when `write` and absent."""
    names = {name: folder.name for name, (kind, folder) in found.items() if kind == "real"}
    path = out / REAL_INPUTS
    if path.is_file():
        saved = read_json(path)
        changed = sorted(n for n in set(names) | set(saved) if saved.get(n) != names.get(n))
        if changed:
            raise ValueError(f"REAL's calls differ from the ones {path} records ({', '.join(changed)}); "
                             "use the REAL that OUT was started with, or a new OUT")
    elif write:
        out.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(names, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def source_digests(folder):
    return {f: sha256((folder / f).read_bytes())
            for f in ("turns.json", "speakers.json", "asr.json", "diarization.json", *SAVED_LINES.values())
            if (folder / f).is_file()}


# ---- the model


class Model:
    """One pinned recap model through mlx-lm or mlx-vlm, greedy, thinking off. Tests replace it with a fake."""

    def __init__(self, name=DEFAULT_MODEL):
        from huggingface_hub import snapshot_download

        self.repo, self.revision, self.loader = MODELS[name]
        path = snapshot_download(repo_id=self.repo, revision=self.revision)
        if Path(path).name != self.revision:
            raise ValueError(f"{self.repo} snapshot {Path(path).name} does not match the pinned {self.revision}")
        # never trust_remote_code: repository code is not run
        if self.loader == "mlx-lm":
            from mlx_lm import load

            self.model, self.tokenizer = load(path)
            self.processor = None
        else:
            from mlx_vlm import load

            self.model, self.processor = load(path)
            self.tokenizer = getattr(self.processor, "tokenizer", self.processor)

    def render(self, prompt):
        return self.tokenizer.apply_chat_template([{"role": "user", "content": prompt}], add_generation_prompt=True,
                                                  enable_thinking=False, tokenize=False)

    def count(self, text):
        return len(self.tokenizer.encode(text, add_special_tokens=False))

    def generate(self, text, max_tokens, stop=None):
        """Returns (reply, tokens generated, whether `stop` ended it). `stop(reply)` is asked every 16 tokens."""
        if self.loader == "mlx-lm":
            from mlx_lm import stream_generate

            stream = stream_generate(self.model, self.tokenizer, prompt=text, max_tokens=max_tokens)
        else:
            from mlx_vlm import stream_generate

            stream = stream_generate(self.model, self.processor, text, max_tokens=max_tokens, temperature=0.0)
        reply, generated = "", 0
        for response in stream:
            reply += response.text
            generated = response.generation_tokens
            if stop and generated % 16 == 0 and stop(reply):
                return reply, generated, True
        # A loop that began in the last few tokens before the cap still counts; a reply that ended by itself doesn't.
        return reply, generated, bool(stop and generated >= max_tokens and stop(reply))

    def reset_peak(self):
        import mlx.core as mx

        mx.reset_peak_memory()

    def peak_bytes(self):
        import mlx.core as mx

        return int(mx.get_peak_memory())


def item_count(notes):
    return sum(len(notes[key]) for key in SECTIONS)


def recap(lines, model, fixes, name=DEFAULT_MODEL):
    """Recap one transcript under the fixes. Returns (run record, notes or None when the reply can't be read)."""
    max_tokens = CAP_TOKENS if "cap-8k" in fixes else MAX_TOKENS
    rules = RULES_ITEM_LIMIT if "item-limit" in fixes else RULES
    numbered = "line-ids" in fixes
    schema = SCHEMA_LINE_IDS if numbered else SCHEMA
    merge_rules = line_ids(RULES) if numbered else RULES
    rules = line_ids(rules) if numbered else rules
    stop = (lambda reply: loop_start(reply) is not None) if "loop-stop" in fixes else None
    parts = transcript.chunks(number_lines(lines) if numbered else lines)
    repo, revision, loader = MODELS[name]
    record = {"model": repo, "model_revision": revision, "model_name": name, "loader": loader,
              "decoding": "greedy", "thinking": False,
              "max_tokens": max_tokens, "chunk_characters": transcript.CHUNK_CHARACTERS, "chunks": len(parts),
              "lines": len(lines)}
    model.reset_peak()
    replies, started = [], time.time()

    def ask(kind, prompt):
        text = model.render(prompt)
        begun = time.time()
        reply, generated, stopped = model.generate(text, max_tokens, stop)
        entry = {"kind": kind, "prompt_tokens": model.count(text), "reply_tokens": generated,
                 "seconds": time.time() - begun, "reply": reply}
        if stopped:
            reply = repair_loop(reply)
            entry.update(loop_stopped=True, repaired=reply)
        replies.append(entry)
        return reply

    def extract(part, number, depth=0):
        """The chunk's notes; with split-retry, an unreadable reply makes each half of the chunk be asked again;
        with salvage, a reply still unreadable keeps the items that read on their own."""
        reply = ask("extract" if depth == 0 else f"extract-split-{depth}",
                    extract_prompt(part, number, len(parts), rules, schema))
        try:
            return [parse_notes(reply)]
        except ValueError:
            if "split-retry" in fixes and depth < SPLIT_DEPTH and len(part) >= 2:
                middle = len(part) // 2
                return extract(part[:middle], number, depth + 1) + extract(part[middle:], number, depth + 1)
            if "salvage" not in fixes:
                raise
        notes, dropped = salvage_notes(reply)
        replies[-1].update(salvaged=True, salvage_items_dropped=dropped)
        return [parse_notes(json.dumps(notes))]

    try:
        notes = [n for i, part in enumerate(parts) for n in extract(part, i + 1)]
        if len(notes) > 1:
            notes = [code_merge(notes) if "code-merge" in fixes
                     else parse_notes(ask("merge", merge_prompt(notes, merge_rules, schema)))]
        final = cited_lines(notes[0], lines) if numbered else notes[0]
        record.update(status="done", items=item_count(final), evidence=check_evidence(final, lines))
    except ValueError as error:  # an unreadable reply is a result to report, not a crash
        record.update(status="failed", reason=str(error))
        final = None
    record.update(seconds=time.time() - started, mlx_peak_bytes=model.peak_bytes(),
                  loops_stopped=sum(bool(r.get("loop_stopped")) for r in replies),
                  splits=sum(r["kind"].startswith("extract-split") for r in replies) // 2,
                  salvaged=sum(bool(r.get("salvaged")) for r in replies),
                  salvage_items_dropped=sum(r.get("salvage_items_dropped", 0) for r in replies),
                  cut_at_cap=sum(r["reply_tokens"] >= max_tokens for r in replies), replies=replies)
    return record, final


def check_model(out, name, write):
    """OUT holds one model's recaps: refuse another model, so run names never mix models. Recaps without a
    model.json are the default model's."""
    path = out / "model.json"
    saved = json.loads(path.read_text())["model"] if path.is_file() else None
    if saved is None and any(out.glob("*/*/run.json")):
        saved = DEFAULT_MODEL
    if saved is not None and saved != name:
        raise ValueError(f"OUT holds {saved}'s recaps; use another OUT for {name}")
    if saved is None and write and name != DEFAULT_MODEL:
        out.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"model": name}) + "\n")


def inside_git(path):
    return any((p / ".git").exists() for p in [path.resolve(), *path.resolve().parents])


def main(argv=None, model_class=Model, convert=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("real", type=Path, help="folder of the saved real-call pipeline outputs")
    parser.add_argument("audio8", type=Path, help="the Audio8 reruns' output folder")
    parser.add_argument("out", type=Path, help="a folder outside Git")
    parser.add_argument("--fix", default="baseline", help="baseline, or fixes joined by + from: " + ", ".join(FIXES))
    parser.add_argument("--model", default=DEFAULT_MODEL, choices=MODELS,
                        help="the recap model (default: the pipeline's); give each model its own OUT")
    parser.add_argument("--inputs", help="comma-separated input names to run (default: all)")
    parser.add_argument("--force", action="store_true", help="rerun inputs that already have a run.json")
    parser.add_argument("--todo", action="store_true", help="print the inputs this run would recap, then stop")
    parser.add_argument("--check-lines", action="store_true",
                        help="rebuild every input's lines under this fix and stop, without the model")
    args = parser.parse_args(argv)
    try:
        fixes = parse_fix(args.fix)
        found = find_inputs(args.real, args.audio8)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    all_found = found  # real-inputs.json records every real call, also when --inputs runs only some
    if args.inputs:
        unknown = sorted(set(args.inputs.split(",")) - set(found))
        if unknown:
            parser.error(f"unknown input {', '.join(unknown)}; inputs: {', '.join(found)}")
        found = {name: found[name] for name in args.inputs.split(",")}
    if inside_git(args.out):
        parser.error("OUT must be outside Git: the recaps quote private calls")
    if convert is None:
        from opencc import OpenCC

        convert = OpenCC("s2tw").convert

    if args.check_lines:
        for name, (kind, folder) in found.items():
            try:
                built = build_lines(kind, folder, fixes, convert)
            except ValueError as error:
                parser.error(str(error))
            same = not ({"segments", "split-lines"} & set(fixes))
            print(f"{name}: {len(built)} lines" + (f", matches {SAVED_LINES[kind]}" if same else ""))
        return

    try:
        check_model(args.out, args.model, write=not args.todo)
        check_real_inputs(args.out, all_found, write=not args.todo)
    except ValueError as error:
        parser.error(str(error))
    todo = [n for n in found if args.force or not (args.out / n / args.fix / "run.json").exists()]
    if args.todo:
        print("\n".join(todo))
        return
    prepared = {}
    for name in todo:
        kind, folder = found[name]
        try:
            prepared[name] = build_lines(kind, folder, fixes, convert)
        except ValueError as error:
            parser.error(str(error))
    model = model_class(args.model) if todo else None
    for name, (kind, folder) in found.items():
        if name not in todo:
            print(f"{name} {args.fix}: already done, skipping (--force reruns it)")
            continue
        lines = prepared[name]
        run_folder = args.out / name / args.fix
        run_folder.mkdir(parents=True, exist_ok=True)
        for stale in ("lines.json", "notes.json", "summary.md", "run.json"):  # an earlier run's files must not outlive it
            (run_folder / stale).unlink(missing_ok=True)
        data = json.dumps(lines, ensure_ascii=False, indent=1).encode() + b"\n"
        (run_folder / "lines.json").write_bytes(data)
        record, notes = recap(lines, model, fixes, args.model)
        record = {"input": name, "kind": kind, "fix": args.fix, "fixes": {f: FIXES[f] for f in fixes},
                  "sources": source_digests(folder), "lines_sha256": sha256(data), **record}
        if notes is not None:
            (run_folder / "notes.json").write_text(json.dumps(notes, ensure_ascii=False, indent=1) + "\n",
                                                   encoding="utf-8")
            (run_folder / "summary.md").write_text(summary_markdown(notes), encoding="utf-8")
        # run.json is written last, so its presence means the input finished (done or failed).
        (run_folder / "run.json").write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{name} {args.fix}: {record['status']}" + (f" ({record['reason']})" if "reason" in record else ""))


if __name__ == "__main__":
    sys.exit(main())
