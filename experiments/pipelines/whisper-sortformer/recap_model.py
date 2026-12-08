"""Step 1's recap, shared by the pipeline's recap stage and the recap setup search (decision 28).

One transcript's lines in, notes out: the prompts, the candidate fixes of step 1 (the pipeline uses
code-merge+loop-stop+split-retry+line-ids+salvage), the thinking settings of step 2 and one pinned model through mlx-lm
or mlx-vlm. Plan: docs/experiments/2026-12-01-recap-setups-by-budget.md. Nothing here reads a run folder; the
pipeline's summary_stage.py and experiments/recap-setups/run.py and step2.py do that.
"""
import json
import re
import time

import pins
import pipeline

MODELS = pins.RECAP_MODELS
DEFAULT_MODEL = pins.QWEN_RECAP  # step 1's model
MLX_CACHE_LIMIT_BYTES = pins.MLX_CACHE_LIMIT_BYTES
MAX_TOKENS = 4096  # the pipeline's output cap
CAP_TOKENS = 8192  # cap-8k
ITEM_LIMIT = 5  # item-limit: at most this many items per section in each chunk's notes
LOOP_REPEATS = 10  # loop-stop: stop a reply once one evidence timestamp appears this many times in a row
SPLIT_CHARACTERS = 200  # split-lines: lines with more text than this are split at sentence ends (lines.py)
SPLIT_DEPTH = 2  # split-retry: halve an unreadable chunk at most this many times (down to quarters)
SECTIONS = pipeline.SECTIONS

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

# Step 1's candidates, in the order a combined name lists them.
FIXES = {
    "cap-8k": f"output cap of {CAP_TOKENS} tokens instead of {MAX_TOKENS}",
    "code-merge": "chunk notes merged in code (sections joined, repeated items' evidence combined), no merge prompt",
    "item-limit": f"a rule of at most {ITEM_LIMIT} items per section in each chunk",
    "segments": "one transcript line per recognizer segment (the pipeline's --keep-asr-segments)",
    "split-lines": f"lines over {SPLIT_CHARACTERS} characters split at sentence ends",
    "loop-stop": f"a reply stopped after {LOOP_REPEATS} repeats of one evidence timestamp, its JSON closed after it",
    "split-retry": f"a chunk whose extract reply can't be read is split in half and each half extracted again, "
                   f"down to {2 ** SPLIT_DEPTH} pieces",
    "line-ids": "each transcript line numbered (L1, L2, ...) and cited by its number, which code maps to the line's "
                "timestamp, so a citation can't fall between lines",
    "salvage": "an extract reply that still can't be read (after split-retry, when combined) keeps the items that "
               "can be read on their own; the broken ones are dropped and counted",
}

# The pipeline's prompts, with step 1's changes added below.
SCHEMA, RULES = pipeline.SCHEMA, pipeline.RULES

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


check_evidence, summary_markdown = pipeline.check_evidence, pipeline.summary_markdown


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
        self.name = name
        self.repo, self.revision, self.loader = MODELS[name]
        path = pins.snapshot(self.repo, self.revision)
        pins.limit_mlx_cache()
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

    parts = pipeline.chunks(number_lines(lines) if numbered else lines)
    repo, revision, loader = MODELS[name]
    record = {"model": repo, "model_revision": revision, "model_name": name, "loader": loader,
              "setting": setting, "decoding": "sampled" if sampling else "greedy", "thinking": thinking,
              **({"thinking_budget": budget, "answer_forced": FORCED_ANSWER} if budget else {}),
              **({"sampling": sampling, "seed": SEED} if sampling else {}),
              "max_tokens": max_tokens, "chunk_characters": pipeline.CHUNK_CHARACTERS, "chunks": len(parts),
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
