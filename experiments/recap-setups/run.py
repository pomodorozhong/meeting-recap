"""Step 1 of the recap setup search: recap every input under one candidate fix for the cut-off and the loop.

Plan: docs/experiments/2026-12-01-recap-setups-by-budget.md (step 1). The recap model is Qwen3.5 9B, pinned as in
the pipeline, with thinking off and greedy decoding; only the fix changes between runs. --model picks one of the
other pinned candidates instead (still thinking off and greedy), to check a fix on them; give each model its own OUT.
Step 2 (step2.py) calls recap() with the other SETTINGS as well.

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
    "minicpm5-2b": ("openbmb/MiniCPM5-2B-MLX", "c8c072dbfbc5ce9c8faf3fbff9665b86fdc29c62", "mlx-lm"),
    "lfm3-1.7b": ("LiquidAI/LFM3-1.7B-MLX-4bit", "91f34088d6946482cbcae11b85d4657093618c34", "mlx-vlm"),
    "spark-x2.6-4b": ("mlx-community/Spark-X2.6-4B-OptiQ-4bit", "6d83e911abefcbbb9c7c595e6517264f36db03dd", "mlx-lm"),
}
DEFAULT_MODEL = "qwen3.5-9b"
# MLX's buffer cache counts in the process's footprint; capped as in the pipeline's pins.py, which says why.
MLX_CACHE_LIMIT_BYTES = 1_000_000_000
MAX_TOKENS = 4096  # the pipeline's output cap
CAP_TOKENS = 8192  # cap-8k
ITEM_LIMIT = 5  # item-limit: at most this many items per section in each chunk's notes
LOOP_REPEATS = 10  # loop-stop: stop a reply once one evidence timestamp appears this many times in a row
SPLIT_DEPTH = 2  # split-retry: halve an unreadable chunk at most this many times (down to quarters)
SECTIONS = ("topics", "decisions", "action_items", "proposals", "open_questions")

# Recap settings, for step 2. "off" is step 1's. The thinking constants and SAMPLING are copied from
# experiments/small-recap-models/run.py (the test checks the copies match); "budget" adds #114's forced answer.
SETTINGS = {
    "off": "thinking off, greedy decoding",
    "thinking": "thinking on, greedy decoding",
    "budget": "thinking closed after the budget, then the answer forced to start with { (#114); greedy decoding",
    "sampled": "thinking on, with the model card's recommended sampling for thinking",
    # #134: sampled thinking that never closes within the cap gets the budget's close and forced answer
    "sampled-budget": "the model card's sampling for thinking, with the thinking closed after the budget and the "
                      "answer forced to start with { (#114)",
}
THINKING_MAX_TOKENS = 16384  # thinking spends tokens before the JSON, as in the recap-stage plan's A2
THINKING_BUDGET = 2048  # the budget closes the thinking after this many reply tokens, as oMLX's thinking_budget does
BUDGET_MAX_TOKENS = THINKING_BUDGET + MAX_TOKENS  # the same room for the JSON as with thinking off
SEED = 0  # the sampled setting's one seed, set before each reply
SAMPLING = {
    # Qwen/Qwen3.5-9B model card at c2022362, "thinking mode for general tasks"
    "qwen3.5-9b": {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0, "presence_penalty": 1.5},
    # MiniCPM5-2B-MLX model card and generation_config.json at c8c072db
    "minicpm5-2b": {"temperature": 1.0, "top_p": 0.95, "min_p": 0.0},
    # LFM3-1.7B-MLX-4bit model card's thinking example and generation_config.json at 91f34088
    "lfm3-1.7b": {"temperature": 0.1, "top_k": 50, "repetition_penalty": 1.1},
    # Spark-X2.6-4B-OptiQ-4bit generation_config.json at 6d83e911
    "spark-x2.6-4b": {"temperature": 1.0, "top_p": 0.95},
}
THINK_START, THINK_END = "<think>", "</think>"  # all four models in SAMPLING open and close their thinking with them
THINK_CLOSES = ("</think>", "<channel|>")  # Gemma 4 closes its thinking channel with <channel|>
THINK_OPENS = ("<think>", "<|channel>")  # and opens it with <|channel>
FORCED_ANSWER = "{"  # #114: after a forced close, the answer must start as a JSON object
# Each model's thinking tags, for the budget: <think> ... </think> unless named here. #135: Gemma 4's chat template
# opens its thinking channel in the reply with <|channel> (then "thought") and closes it with <channel|>.
THINKING_TAGS = {"gemma4-e2b": ("<|channel>", "<channel|>")}
BUDGET_MODELS = tuple(SAMPLING) + tuple(THINKING_TAGS)


def thinking_tags(name):
    """(open tag, close tag) of a model's thinking."""
    return THINKING_TAGS.get(name, (THINK_START, THINK_END))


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
    """Read the model's JSON object, tolerating thinking text, a code fence or text around it."""
    text = answer_part(text)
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


def answer_part(text):
    """The reply after its thinking: anything after the last close tag, with a whole <think> block removed."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    for close in THINK_CLOSES:
        if close in text:
            text = text.rsplit(close, 1)[1]
    return text


def answer_start(reply, prompt_open=False):
    """Where the answer begins in a thinking reply: after the last close tag, or None while the thinking is open.

    The thinking is open when the prompt ended inside it (`prompt_open`) or the reply opened it. A reply that never
    thought, with the thinking neither opened nor closed, is all answer."""
    ends = [reply.rfind(close) + len(close) for close in THINK_CLOSES if close in reply]
    if ends:
        return max(ends)
    return None if prompt_open or any(opening in reply for opening in THINK_OPENS) else 0


def capped_in_thinking(reply, reply_tokens, max_tokens, prompt_open=False):
    """A thinking reply that reached the cap with its thinking still open: any JSON in it is a draft, not the answer.
    A reply that never opened its thinking is an answer, so it is left for the parser and salvage."""
    return reply_tokens >= max_tokens - 1 and answer_start(reply, prompt_open) is None


def salvage_notes(text):
    """salvage: (notes, items dropped) from a reply json can't read, keeping each item that reads on its own.

    The model writes one item per block: a line that starts with "{" and either ends the item itself or is closed
    by a later "}" line at the same indent. A block that doesn't parse, or is never closed, is dropped and counted.
    Raises ValueError when no section can be found or no item survives."""
    text = answer_part(text)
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


class ThinkingBudget:
    """A logits processor that closes the thinking after `budget` reply tokens, as oMLX's ThinkingBudgetProcessor does.

    Copied from experiments/small-recap-models/run.py. Both mlx-lm and mlx-vlm call a processor once per reply token
    with every token so far, the prompt first. Once the reply reaches the budget without the close tag, it forces
    `force` one token at a time, then does nothing. If the model closes its thinking itself, it never acts. Here
    `force` is a newline, the tag, a blank line and FORCED_ANSWER (#114), so a forced close is followed by an answer.

    It only acts while the thinking is open: from the start when the prompt ends inside an open thinking block
    (`opened`), or else from when the reply writes `open_ids`. A reply that never opens its thinking is left alone,
    so the close tag is never forced into an answer.
    """

    def __init__(self, close_ids, force, budget, open_ids=(), opened=True):
        self.close_ids, self.force, self.budget = list(close_ids), list(force), budget
        self.open_ids, self.opened = list(open_ids), opened
        self.prompt_length, self.reply, self.forced, self.done = None, [], 0, False

    def __call__(self, tokens, logits):
        if self.prompt_length is None:
            self.prompt_length = len(tokens)
        else:
            self.reply.append(int(tokens[-1].item()))
        if self.done:
            return logits
        if not self.opened:
            self.opened = bool(self.open_ids) and self.reply[-len(self.open_ids):] == self.open_ids
            if not self.opened:
                return logits
        if self.forced == 0 and self.reply[-len(self.close_ids):] == self.close_ids:
            self.done = True
            return logits
        if self.forced == 0 and len(self.reply) < self.budget:
            return logits
        if self.forced == len(self.force):
            self.done = True
            return logits
        import mlx.core as mx

        token = self.force[self.forced]
        self.forced += 1
        keep = mx.arange(logits.shape[-1]) == token
        return mx.where(keep, logits, mx.array(-float("inf"), dtype=logits.dtype))


def thinking_open(text, tags=(THINK_START, THINK_END)):
    """Whether a rendered prompt ends inside an open thinking block, as the thinking-on templates leave it."""
    return text.rfind(tags[0]) > text.rfind(tags[1])


def forced_close(encode, close=THINK_END):
    """The tokens a budget forces: the close tag on its own line, a blank line, then the start of the answer."""
    return encode("\n" + close + "\n\n" + FORCED_ANSWER)


class ReplyOnly:
    """Runs a penalty processor on the reply tokens only, leaving out the prompt that comes first."""

    def __init__(self, processor):
        self.processor, self.prompt_length = processor, None

    def __call__(self, tokens, logits):
        if self.prompt_length is None:
            self.prompt_length = len(tokens)
        return self.processor(tokens[self.prompt_length:], logits)


class Model:
    """One pinned recap model through mlx-lm or mlx-vlm, greedy unless sampled, thinking off unless asked. Tests
    replace it with a fake."""

    def __init__(self, name=DEFAULT_MODEL):
        from huggingface_hub import snapshot_download

        self.name = name
        self.repo, self.revision, self.loader = MODELS[name]
        path = snapshot_download(repo_id=self.repo, revision=self.revision)
        if Path(path).name != self.revision:
            raise ValueError(f"{self.repo} snapshot {Path(path).name} does not match the pinned {self.revision}")
        import mlx.core as mx

        mx.set_cache_limit(MLX_CACHE_LIMIT_BYTES)
        # never trust_remote_code: repository code is not run
        if self.loader == "mlx-lm":
            from mlx_lm import load

            self.model, self.tokenizer = load(path)
            self.processor = None
        else:
            from mlx_vlm import load

            self.model, self.processor = load(path)
            self.tokenizer = getattr(self.processor, "tokenizer", self.processor)

    def render(self, prompt, thinking=False):
        return self.tokenizer.apply_chat_template([{"role": "user", "content": prompt}], add_generation_prompt=True,
                                                  enable_thinking=thinking, tokenize=False)

    def count(self, text):
        return len(self.tokenizer.encode(text, add_special_tokens=False))

    def budget(self, budget, text):
        encode = lambda piece: self.tokenizer.encode(piece, add_special_tokens=False)
        start, end = thinking_tags(self.name)
        if self.name in THINKING_TAGS:
            # The model writes its own tags as single special tokens; split into pieces, they would never match.
            for tag in (start, end):
                if len(encode(tag)) != 1:
                    raise ValueError(f"{self.name}'s tokenizer splits {tag} into {len(encode(tag))} tokens, "
                                     "so the budget couldn't see the model write it")
        return ThinkingBudget(encode(end), forced_close(encode, end), budget, open_ids=encode(start),
                              opened=thinking_open(text, (start, end)))

    def generate(self, text, max_tokens, stop=None, budget=None, sampling=None):
        """Returns (reply, tokens generated, whether `stop` ended it). `stop(reply)` is asked every 16 tokens.

        `budget` closes the thinking after that many tokens; `sampling` is a model card's SAMPLING entry, with SEED
        set before the reply. Without them the reply is greedy, as in step 1."""
        processors = [self.budget(budget, text)] if budget else []
        sampling = sampling or {}
        # The repetition penalty counts the prompt and the reply, as in Transformers, whose settings the cards that
        # use it give. The presence penalty counts only the reply, as in vLLM and the OpenAI API, whose option it is.
        repetition = {"repetition_penalty": sampling["repetition_penalty"],
                      "repetition_context_size": max_tokens} if "repetition_penalty" in sampling else {}
        if sampling:
            import mlx.core as mx

            mx.random.seed(SEED)
        if "presence_penalty" in sampling:  # for either loader, as in experiments/small-recap-models
            from mlx_lm.sample_utils import make_presence_penalty

            processors.append(ReplyOnly(make_presence_penalty(sampling["presence_penalty"], max_tokens)))
        if self.loader == "mlx-lm":
            from mlx_lm import stream_generate
            from mlx_lm.sample_utils import make_logits_processors, make_sampler

            processors += make_logits_processors(**repetition) if repetition else []
            sampler = make_sampler(temp=sampling.get("temperature", 0.0), top_p=sampling.get("top_p", 0.0),
                                   min_p=sampling.get("min_p", 0.0), top_k=sampling.get("top_k", 0))
            stream = stream_generate(self.model, self.tokenizer, prompt=text, max_tokens=max_tokens, sampler=sampler,
                                     logits_processors=processors or None)
        else:
            from mlx_vlm import stream_generate

            options = {"temperature": sampling.get("temperature", 0.0), **repetition}
            options.update({key: sampling[key] for key in ("top_p", "top_k", "min_p") if key in sampling})
            if processors:
                options["logits_processors"] = processors
            stream = stream_generate(self.model, self.processor, text, max_tokens=max_tokens, **options)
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


def check_setting(name, setting):
    """Refuse a setting the model can't take."""
    if setting not in SETTINGS:
        raise ValueError(f"unknown setting {setting}; choose from {', '.join(SETTINGS)}")
    if setting in ("sampled", "sampled-budget") and name not in SAMPLING:
        raise ValueError(f"no recommended thinking sampling for {name}")
    if setting in ("budget", "sampled-budget") and name not in BUDGET_MODELS:
        raise ValueError(f"{name} has no known thinking tags, so the budget can't close its thinking")


def recap(lines, model, fixes, name=DEFAULT_MODEL, setting="off"):
    """Recap one transcript under the fixes. Returns (run record, notes or None when the reply can't be read)."""
    check_setting(name, setting)
    thinking = setting != "off"
    budget = THINKING_BUDGET if setting in ("budget", "sampled-budget") else None
    sampling = SAMPLING[name] if setting in ("sampled", "sampled-budget") else None
    if not thinking:
        max_tokens = CAP_TOKENS if "cap-8k" in fixes else MAX_TOKENS
    else:
        max_tokens = BUDGET_MAX_TOKENS if budget else THINKING_MAX_TOKENS
    rules = RULES_ITEM_LIMIT if "item-limit" in fixes else RULES
    numbered = "line-ids" in fixes
    schema = SCHEMA_LINE_IDS if numbered else SCHEMA
    merge_rules = line_ids(RULES) if numbered else RULES
    rules = line_ids(rules) if numbered else rules
    def answer_from(reply, prompt_open):  # where the answer starts: the whole reply with thinking off
        return answer_start(reply, prompt_open) if thinking else 0

    def loop_stop(prompt_open):  # reads the answer only, so a timestamp repeated while thinking never stops it
        def looped(reply):
            start = answer_from(reply, prompt_open)
            return start is not None and loop_start(reply[start:]) is not None

        return looped if "loop-stop" in fixes else None

    parts = transcript.chunks(number_lines(lines) if numbered else lines)
    repo, revision, loader = MODELS[name]
    record = {"model": repo, "model_revision": revision, "model_name": name, "loader": loader,
              "setting": setting, "decoding": "sampled" if sampling else "greedy", "thinking": thinking,
              **({"thinking_budget": budget, "answer_forced": FORCED_ANSWER} if budget else {}),
              **({"sampling": sampling, "seed": SEED} if sampling else {}),
              "max_tokens": max_tokens, "chunk_characters": transcript.CHUNK_CHARACTERS, "chunks": len(parts),
              "lines": len(lines)}
    model.reset_peak()
    replies, started = [], time.time()

    def ask(kind, prompt):
        text = model.render(prompt, thinking) if thinking else model.render(prompt)
        prompt_open = thinking and thinking_open(text, thinking_tags(name))  # the model's own tags, as the budget's
        begun = time.time()
        options = {"budget": budget, "sampling": sampling} if thinking else {}
        reply, generated, stopped = model.generate(text, max_tokens, loop_stop(prompt_open), **options)
        entry = {"kind": kind, "prompt_tokens": model.count(text), "reply_tokens": generated,
                 "seconds": time.time() - begun, "reply": reply}
        if stopped:
            start = answer_from(reply, prompt_open)
            reply = reply[:start] + repair_loop(reply[start:])
            entry.update(loop_stopped=True, repaired=reply)
        elif thinking and capped_in_thinking(reply, generated, max_tokens, prompt_open):
            reply = ""  # a draft inside unclosed thinking is not an answer: read as unreadable
            entry.update(capped_in_thinking=True)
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
                  mlx_cache_limit_bytes=MLX_CACHE_LIMIT_BYTES,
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
