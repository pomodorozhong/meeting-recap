"""Apple's on-device language model (FoundationModels' SystemLanguageModel) as one more recap candidate (#70).

Plan and results: docs/experiments/2026-12-18-apple-foundation-model-recap.md. The recap is the pipeline's
recap_model.recap() with step 1's fixes (code-merge+loop-stop+split-retry+line-ids+salvage), thinking off, as the
other candidates run it (decision 28); only the model changes. The model runs in a macOS system service, reached
through the Swift helper in apple/ (one JSON request per line), so there is no model file to pin: the macOS build
stands for its version.

    experiments/recap-setups/run.sh apple STEP3 OUT [--setting plain|guided] [--prompt zh|en|fallback]
        [--guardrails permissive|default] [--calls NAME ...] [--chunk-characters N]
    .venv/bin/python experiments/recap-setups/apple.py --info

STEP3 is step 3's output folder (one <call>/ folder per synthetic call, holding recaps/<setup>/lines.json); the lines
every step 3 recap of a call read (they must all match) are recapped again, so each Apple recap reads exactly the
transcript the Qwen, MiniCPM5, Gemma4, LFM3 and Spark recaps read. OUT/<call>/apple-<setting>[-guarded]/ gets
lines.json, notes.json, summary.md and run.json, as run.py writes them (the folder name adds the prompt when it isn't
zh, and -guarded with Apple's default guardrails).

Settings: plain asks for the same JSON as text, with the same prompt as every other model; guided asks for it
through guided generation (a schema of the notes), which can't return unreadable JSON. The model refuses some prompts
as an unsupported language: --prompt en sends the prompt in English instead, and fallback sends the English one only
after the Mandarin one is refused. It refuses even a short Mandarin checklist prompt under its default guardrails, so
the default here is permissiveContentTransformations, Apple's setting for transforming the user's own text. The context window is 4,096
tokens for prompt and reply together, so the transcript is cut into chunks of --chunk-characters (default 1,500)
instead of the pipeline's 6,000, which would not fit in Mandarin; each reply's cap is what the window has left.
"""
import argparse
import functools
import json
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "whisper-sortformer"))
import recap_model  # noqa: E402

HELPER = Path(__file__).resolve().parent / "apple" / ".build" / "release" / "AppleRecap"
FIX = "code-merge+loop-stop+split-retry+line-ids+salvage"  # the pipeline's, as every step 2 and 3 recap
CHUNK_CHARACTERS = 1500  # Mandarin is about one token per character; this leaves about 2,000 tokens for the reply
REPLY_MARGIN = 64  # tokens kept free of the reply cap, for the session's own wrapping of the prompt
SERVICE = "TGOnDeviceInferenceProviderService"  # the system process that runs the model
SETTINGS = {"plain": "the recap prompt, reply read as text; greedy",
            "guided": "the recap prompt with guided generation to a schema of the notes; greedy"}
PROMPTS = {"zh": "the pipeline's prompt, in Mandarin, as every other model gets it",
           "en": "the pipeline's prompt translated into English",
           "fallback": "the pipeline's prompt; when the model refuses its language, the English translation instead"}

# The pipeline's extract prompt in English, for the model's language check (unsupportedLanguageOrLocale), which
# refused the Mandarin prompt around English or mixed transcripts on 2026-12-18. The rules say the same as
# recap_model.line_ids(RULES), except that the notes are written in the transcript's language, not always in
# Traditional Chinese.
EN_ASK = "List its topics, decisions, action items, proposals and open questions."
EN_RULES = """Rules:
- Use only what the transcript says; do not guess. Write in the transcript's language, keeping English terms as they are.
- decisions holds only what the meeting clearly agreed or settled; suggestions or anything not settled go in proposals; questions without an answer go in open_questions.
- An action item's owner is the speaker label only when the transcript clearly names who is responsible, otherwise null; due is the stated deadline in the transcript's words only when one is given, otherwise null.
- Each item's evidence lists the transcript line numbers that support it (the L number at the start of the line, such as L12), which must appear in the transcript.
- At most 8 topics, each summary one or two sentences.
- Output only one JSON object, in this format, with no other text:"""
ZH_ASK = "請整理出主題、決議、待辦事項、提議與未解決問題。"
ZH_TRANSCRIPT = "\n\n逐字稿：\n"


def english(prompt):
    """The English translation of one of recap_model.extract_prompt's line-ids prompts; refuses any other prompt."""
    rules = recap_model.line_ids(recap_model.RULES)
    head, found, transcript = prompt.partition(ZH_TRANSCRIPT)
    whole = re.fullmatch(r"這是一場會議的逐字稿。", head.split(ZH_ASK)[0])
    part = re.fullmatch(r"這是會議逐字稿的第 (\d+)/(\d+) 段。", head.split(ZH_ASK)[0])
    expected = f"{ZH_ASK}\n\n{rules}\n{recap_model.SCHEMA_LINE_IDS}"
    if not found or not (whole or part) or not head.endswith(expected):
        raise ValueError("not a line-ids extract prompt, so it has no English translation")
    where = ("This is a meeting transcript." if whole else
             f"This is part {part.group(1)} of {part.group(2)} of a meeting transcript.")
    return f"{where} {EN_ASK}\n\n{EN_RULES}\n{recap_model.SCHEMA_LINE_IDS}\n\nTranscript:\n{transcript}"


class Helper:
    """The Swift helper as a function from one request to its reply."""

    def __init__(self, path=HELPER):
        if not path.is_file():
            raise SystemExit(f"no {path}; build it with swift build -c release --package-path {path.parents[2]}")
        self.process = subprocess.Popen([str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                        encoding="utf-8")

    def __call__(self, request):
        self.process.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())


RETRY_KINDS = ("other", "unknown", "rateLimited", "concurrentRequests")  # errors that say nothing about the prompt
RETRY_WAITS = (2, 4, 8, 16, 32)  # seconds; the model service sometimes fails a request (ModelManagerError 1013)


class Retrying:
    """A transport that retries a request failing with one of RETRY_KINDS after each of RETRY_WAITS, and counts the
    retries; the last failure is returned as it came."""

    def __init__(self, transport, waits=RETRY_WAITS, sleep=time.sleep):
        self.transport, self.waits, self.sleep, self.retries = transport, waits, sleep, []

    def __call__(self, request):
        reply = self.transport(request)
        for wait in self.waits:
            if reply.get("kind") not in RETRY_KINDS:
                break
            self.retries.append({"op": request.get("op"), "error": reply["error"][:300]})
            self.sleep(wait)
            reply = self.transport(request)
        return reply


class ServiceMemory:
    """Samples the resident memory of the model's system service every `interval` seconds, with `ps`.

    The service belongs to another user, so `footprint` and MLX's own counters can't see it; resident size is what
    ps can read. It misses memory the service maps outside its resident set, so it is a lower bound."""

    def __init__(self, interval=0.25):
        self.interval, self.peak, self.stop, self.thread = interval, 0, threading.Event(), None

    def sample(self):
        out = subprocess.run(["ps", "-axo", "rss=,comm="], capture_output=True, text=True).stdout
        return sum(int(line.split(None, 1)[0]) * 1024 for line in out.splitlines() if SERVICE in line)

    def start(self):
        self.stop.clear()
        self.peak = self.sample()

        def loop():
            while not self.stop.wait(self.interval):
                self.peak = max(self.peak, self.sample())

        self.thread = threading.Thread(target=loop, daemon=True)
        self.thread.start()

    def finish(self):
        self.stop.set()
        if self.thread:
            self.thread.join()
        return self.peak


class AppleModel:
    """recap_model.Model's interface (render, count, generate, reset_peak, peak_bytes) over the Swift helper.

    `transport` maps one request to its reply (Helper, or a fake in tests). A generation error (the guardrails, the
    context window, an unsupported language) is kept in `errors` and returned as an empty reply, which the recap reads
    as unreadable, so split-retry halves the chunk as it would for broken JSON."""

    name = "apple-foundation-model"

    def __init__(self, transport, setting="plain", guardrails="permissive", memory=None, prompt="zh"):
        self.transport, self.setting, self.guardrails, self.prompt = transport, setting, guardrails, prompt
        self.memory = memory
        self.info = transport({"op": "info"})
        if not self.info.get("available"):
            raise SystemExit(f"SystemLanguageModel is not available: {self.info.get('availability')}")
        self.context = int(self.info["context_size"])
        self.errors, self.calls = [], []

    def render(self, prompt, thinking=False):
        if thinking:
            raise ValueError("the system model has no thinking setting")
        return prompt  # the session wraps the prompt in the model's own template

    def count(self, text):
        reply = self.transport({"op": "count", "text": text})
        if "error" in reply:
            raise RuntimeError(f"token count failed: {reply['error']}")
        return reply["tokens"]

    def generate(self, text, max_tokens, stop=None, budget=None, sampling=None):
        if budget or sampling:
            raise ValueError("the system model runs greedy with thinking off only")
        languages = {"zh": ["zh"], "en": ["en"], "fallback": ["zh", "en"]}[self.prompt]
        for language in languages:
            prompt = english(text) if language == "en" else text
            room = self.context - self.count(prompt) - REPLY_MARGIN
            cap = max(1, min(max_tokens, room))
            reply = self.transport({"op": "generate", "prompt": prompt, "max_tokens": cap,
                                    "guided": self.setting == "guided", "guardrails": self.guardrails})
            self.calls.append({"prompt": language, "cap": cap, "seconds": reply.get("seconds"),
                               "error": reply.get("kind"), "transcript_tokens": reply.get("transcript_tokens")})
            if reply.get("kind") != "unsupportedLanguageOrLocale":
                break
        if "error" in reply:
            self.errors.append({"kind": reply["kind"], "error": reply["error"]})
            return "", 0, False
        text = reply["reply"]
        # stop (loop-stop) is checked once at the end: the helper returns whole replies, not a stream.
        return text, reply["reply_tokens"], bool(stop and stop(text))

    def reset_peak(self):
        if self.memory:
            self.memory.start()

    def peak_bytes(self):
        return self.memory.finish() if self.memory else 0


def step3_lines(folder):
    """The lines every step 3 recap of one call read; refuses a call whose recaps read different lines."""
    found = {path.read_bytes() for path in sorted(folder.glob("recaps/*/lines.json"))}
    if not found:
        raise ValueError(f"{folder.name}: no recaps/*/lines.json")
    if len(found) > 1:
        raise ValueError(f"{folder.name}: its step 3 recaps read different lines")
    return json.loads(found.pop())


def recap_call(lines, model, chunk_characters=CHUNK_CHARACTERS):
    """recap_model.recap() with this model and smaller chunks; returns (record, notes)."""
    original = recap_model.pipeline.chunks
    recap_model.pipeline.chunks = functools.partial(original, size=chunk_characters)
    try:
        record, notes = recap_model.recap(lines, model, recap_model.parse_fix(FIX), name="qwen3.5-9b", setting="off")
    finally:
        recap_model.pipeline.chunks = original
    # recap() describes a pinned MLX model; replace that with what ran.
    for key in ("model", "model_revision", "model_name", "loader", "mlx_peak_bytes", "mlx_cache_limit_bytes"):
        record.pop(key, None)
    record.update(model="SystemLanguageModel.default", model_name=model.name, loader="FoundationModels",
                  os=model.info["os"], context_size=model.context, apple_setting=model.setting,
                  setting_description=SETTINGS[model.setting], guardrails=model.guardrails,
                  prompt_language=model.prompt, prompt_description=PROMPTS[model.prompt],
                  chunk_characters=chunk_characters, fix=FIX, generation_errors=model.errors,
                  service_rss_peak_bytes=model.peak_bytes(), calls=model.calls,
                  retries=list(getattr(model.transport, "retries", [])))
    model.errors, model.calls = [], []
    if hasattr(model.transport, "retries"):
        model.transport.retries = []
    return record, notes


def main(argv=None, transport=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step3", type=Path, nargs="?")
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--setting", choices=SETTINGS, default="plain")
    parser.add_argument("--guardrails", choices=("permissive", "default"), default="permissive")
    parser.add_argument("--prompt", choices=PROMPTS, default="zh")
    parser.add_argument("--calls", nargs="*", help="only these calls (default: every call in STEP3)")
    parser.add_argument("--chunk-characters", type=int, default=CHUNK_CHARACTERS)
    parser.add_argument("--info", action="store_true", help="print the model's availability and stop")
    parser.add_argument("--force", action="store_true", help="rerun calls that already have a run.json")
    args = parser.parse_args(argv)
    transport = Retrying(transport or Helper())
    if args.info:
        print(json.dumps(transport({"op": "info"}), ensure_ascii=False, indent=1))
        return 0
    if not (args.step3 and args.out):
        parser.error("STEP3 and OUT are needed unless --info")
    model = AppleModel(transport, args.setting, args.guardrails, ServiceMemory(), args.prompt)
    calls = args.calls or sorted(p.name for p in args.step3.iterdir() if (p / "recaps").is_dir())
    label = (f"apple-{args.setting}" + ("" if args.prompt == "zh" else f"-{args.prompt}")
             + ("-guarded" if args.guardrails == "default" else ""))
    for call in calls:
        folder = args.out / call / label
        if (folder / "run.json").is_file() and not args.force:
            print(f"{call}: done, skipping")
            continue
        lines = step3_lines(args.step3 / call)
        folder.mkdir(parents=True, exist_ok=True)
        for stale in ("notes.json", "summary.md", "run.json"):
            (folder / stale).unlink(missing_ok=True)
        (folder / "lines.json").write_text(json.dumps(lines, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        started = time.time()
        record, notes = recap_call(lines, model, args.chunk_characters)
        if notes is not None:
            (folder / "notes.json").write_text(json.dumps(notes, ensure_ascii=False, indent=1) + "\n",
                                               encoding="utf-8")
            (folder / "summary.md").write_text(recap_model.summary_markdown(notes), encoding="utf-8")
        (folder / "run.json").write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{call}: {record['status']}, {record.get('items', 0)} items, {record['chunks']} chunks, "
              f"{len(record['generation_errors'])} errors, {len(record['retries'])} retries, {time.time() - started:.1f} s",
              flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
