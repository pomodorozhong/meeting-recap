"""Step 1 of the recap setup search on generated transcripts, with the model replaced by a fake."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / path).rsplit("/", 1)[0])
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


lines = load("experiments/recap-setups/lines.py", "recap_setups_lines")
sys.modules["lines"] = lines  # run.py imports lines
run = load("experiments/recap-setups/run.py", "recap_setups_run")
scores = load("experiments/recap-setups/scores.py", "recap_setups_scores")
pipeline = load("experiments/pipelines/whisper-sortformer/pipeline.py", "pipeline_for_recap_setups")
pins = load("experiments/pipelines/whisper-sortformer/pins.py", "pins_for_recap_setups")
small = load("experiments/small-recap-models/run.py", "small_recap_run_for_recap_setups")

NOTES = {"topics": [{"title": "t", "summary": "s", "evidence": ["00:00:00"]}],
         "decisions": [{"text": "d", "evidence": ["00:00:05"]}],
         "action_items": [], "proposals": [], "open_questions": []}

# Two Whisper segments of one speaker, close together: merged into one line unless segments are kept.
ASR = {"segments": [
    {"text": "第一句。", "words": [{"word": "第一", "start": 0.0, "end": 0.5}, {"word": "句。", "start": 0.5, "end": 1.0}]},
    {"text": "第二句。", "words": [{"word": "第二", "start": 1.2, "end": 1.6}, {"word": "句。", "start": 1.6, "end": 2.0}]},
    {"text": "Next one.", "words": [{"word": " Next", "start": 5.0, "end": 5.4}, {"word": " one.", "start": 5.4, "end": 6.0}]},
]}
DIARIZATION = [{"speaker_id": "0", "start_seconds": 0.0, "end_seconds": 2.0},
               {"speaker_id": "1", "start_seconds": 4.5, "end_seconds": 6.0}]
SPEAKERS = {"labels": {"0": "Speaker A", "1": "Speaker B"}}


class FakeModel:
    instances = []
    replies = None  # a list of replies to give in turn; else NOTES as JSON

    def __init__(self, name=None):
        self.name = name
        self.prompts = []
        FakeModel.instances.append(self)

    def render(self, prompt):
        return "N|" + prompt

    def count(self, text):
        return len(text)

    def generate(self, text, max_tokens, stop=None):
        self.prompts.append((text, max_tokens))
        reply = FakeModel.replies.pop(0) if FakeModel.replies else json.dumps(NOTES)
        tokens = max_tokens if "CAP" in reply else len(reply) // 4
        return reply, tokens, bool(stop and stop(reply))

    def reset_peak(self):
        pass

    def peak_bytes(self):
        return 7 * 10**9


def write_call(folder, saved_name, keep_segments):
    folder.mkdir(parents=True)
    turns = lines.attach(ASR, DIARIZATION, keep_segments=keep_segments)
    built = lines.transcript_lines(lines.named_turns(turns, SPEAKERS["labels"]))
    for name, data in (("asr.json", ASR), ("diarization.json", DIARIZATION), ("turns.json", turns),
                       ("speakers.json", SPEAKERS), (saved_name, built)):
        (folder / name).write_text(json.dumps(data, ensure_ascii=False))


def make_inputs(base):
    real, audio8 = base / "real", base / "audio8"
    for call in ("call-1", "call-2"):
        write_call(real / call, "lines.json", keep_segments=True)
    for relative in run.CELLS.values():
        write_call(audio8 / relative, ".summary-input.json", keep_segments=False)
    return real, audio8


class CopiesMatchPipeline(unittest.TestCase):
    def test_lines_match(self):
        for keep in (False, True):
            ours = lines.attach(ASR, DIARIZATION, keep_segments=keep)
            self.assertEqual(ours, pipeline.attach(ASR, DIARIZATION, keep_segments=keep))
            self.assertEqual(lines.transcript_lines(lines.named_turns(ours, SPEAKERS["labels"], str.upper)),
                             pipeline.transcript_lines(pipeline.named_turns(ours, SPEAKERS["labels"], str.upper)))
        text = [f"[00:00:{i:02d}] Speaker A: " + "字" * 900 for i in range(20)]
        self.assertEqual(lines.chunks(text), pipeline.chunks(text))
        self.assertEqual(lines.CHUNK_CHARACTERS, pipeline.CHUNK_CHARACTERS)
        self.assertEqual(lines.MAX_GAP_SECONDS, pipeline.MAX_GAP_SECONDS)

    def test_prompts_and_model_match(self):
        self.assertEqual(run.SCHEMA, pipeline.SCHEMA)
        self.assertEqual(run.RULES, pipeline.RULES)
        text = ["[00:00:01] Speaker A: hi", "[00:00:05] Speaker B: ok"]
        self.assertEqual(run.extract_prompt(text, 1, 2), pipeline.extract_prompt(text, 1, 2))
        self.assertEqual(run.extract_prompt(text), pipeline.extract_prompt(text))
        self.assertEqual(run.merge_prompt([NOTES]), pipeline.merge_prompt([NOTES]))
        self.assertEqual((run.MODEL_REPO, run.MODEL_REVISION), (pins.SUMMARY_REPO, pins.SUMMARY_REVISION))
        self.assertEqual(run.MODELS[run.DEFAULT_MODEL][:2], (run.MODEL_REPO, run.MODEL_REVISION))
        self.assertEqual(run.MODELS, {name: small.MODELS[name] for name in run.MODELS})
        notes = run.parse_notes("```json\n" + json.dumps(NOTES) + "\n```")
        self.assertEqual(notes, pipeline.parse_notes(json.dumps(NOTES)))
        self.assertEqual(run.summary_markdown(notes), pipeline.summary_markdown(notes))
        theirs = json.loads(json.dumps(notes))
        self.assertEqual(run.check_evidence(notes, text), pipeline.check_evidence(theirs, text))

    def test_item_limit_changes_only_its_rule(self):
        self.assertIn(run.ITEM_LIMIT_RULE, run.RULES_ITEM_LIMIT)
        self.assertEqual(run.RULES_ITEM_LIMIT.replace(run.ITEM_LIMIT_RULE, ""), run.RULES)


class Fixes(unittest.TestCase):
    def test_parse_fix(self):
        self.assertEqual(run.parse_fix("baseline"), [])
        self.assertEqual(run.parse_fix("code-merge+loop-stop"), ["code-merge", "loop-stop"])
        with self.assertRaises(ValueError):
            run.parse_fix("loop-stop+code-merge")
        with self.assertRaises(ValueError):
            run.parse_fix("bigger-model")
        with self.assertRaises(ValueError):
            run.parse_fix("cap-8k+cap-8k")

    def test_loop_is_found_and_repaired(self):
        head = '{\n "topics": [\n  {"title": "a", "summary": "b", "evidence": ["00:00:00"]},\n  {"title": "c", "evidence": [\n'
        looping = head + ",\n".join(['   "00:02:05"'] * 30) + ',\n   "00:0'
        self.assertIsNotNone(run.loop_start(looping))
        notes = run.parse_notes(run.repair_loop(looping))
        self.assertEqual([t["evidence"] for t in notes["topics"]], [["00:00:00"], ["00:02:05"]])
        # Nine repeats, or repeats with other text between them, are not a loop.
        self.assertIsNone(run.loop_start(head + ",".join(['"00:02:05"'] * 9)))
        self.assertIsNone(run.loop_start(" ".join(['{"evidence": ["00:02:05"]}'] * 30)))

    def test_close_json(self):
        self.assertEqual(json.loads(run.close_json('{"a": [{"b": "x\\"y')), {"a": [{"b": 'x"y'}]})
        self.assertEqual(json.loads(run.close_json('{"a": [1, 2,\n')), {"a": [1, 2]})

    def test_code_merge(self):
        first = {**{k: [] for k in run.SECTIONS}, "decisions": [{"text": "same  thing", "evidence": ["00:00:01"]}]}
        second = {**{k: [] for k in run.SECTIONS},
                  "decisions": [{"text": "same thing", "evidence": ["00:10:00"]}, {"text": "other", "evidence": []}]}
        merged = run.code_merge([first, second])
        self.assertEqual(merged["decisions"], [{"text": "same  thing", "evidence": ["00:00:01", "00:10:00"]},
                                               {"text": "other", "evidence": []}])
        self.assertEqual(first["decisions"][0]["evidence"], ["00:00:01"])  # inputs are left alone

    def test_split_long(self):
        turn = {"speaker": "Speaker A", "start_seconds": 0.0, "end_seconds": 100.0, "text": "一二三。" * 100}
        pieces = lines.split_long([turn], size=200)
        self.assertEqual("".join(p["text"] for p in pieces), turn["text"])
        self.assertTrue(all(len(p["text"]) <= 200 for p in pieces))
        self.assertEqual([p["start_seconds"] for p in pieces], [0.0, 50.0])
        short = {**turn, "text": "短句。"}
        self.assertEqual(lines.split_long([short]), [short])
        english = {**turn, "text": "One sentence here. " * 30}
        self.assertTrue(all(p["text"].endswith(".") for p in lines.split_long([english])))


class EndToEnd(unittest.TestCase):
    def run_main(self, *argv):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            run.main(list(argv), model_class=FakeModel, convert=lambda text: text)
        return output.getvalue()

    def test_check_lines_and_refusals(self):
        with tempfile.TemporaryDirectory() as temp:
            real, audio8 = make_inputs(Path(temp))
            printed = self.run_main(str(real), str(audio8), temp + "/out", "--check-lines")
            self.assertIn("real-01: 3 lines, matches lines.json", printed)
            self.assertIn("audio8-pairs-turbo-who: 2 lines, matches .summary-input.json", printed)
            printed = self.run_main(str(real), str(audio8), temp + "/out", "--fix", "segments", "--check-lines")
            self.assertIn("audio8-pairs-turbo-who: 3 lines", printed)
            (real / "call-2" / "lines.json").write_text('["[00:00:00] Speaker A: changed"]')
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                self.run_main(str(real), str(audio8), temp + "/out", "--check-lines")
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                self.run_main(str(real), str(audio8), str(ROOT / "out"), "--todo")

    def test_runs_and_scores(self):
        with tempfile.TemporaryDirectory() as temp:
            real, audio8 = make_inputs(Path(temp))
            out = Path(temp) / "out"
            FakeModel.instances = []
            self.run_main(str(real), str(audio8), str(out))
            self.assertEqual(len(FakeModel.instances), 1)
            self.assertIn("already done", self.run_main(str(real), str(audio8), str(out)))
            self.assertEqual(len(FakeModel.instances), 1)
            # The loop fix: one input loops at the cap and keeps 1 of its 2 items once repaired, another loses all of them.
            looping = '{"topics": [{"title": "t", "evidence": [' + ", ".join(['"00:00:00"'] * 40) + ', "CAP'
            FakeModel.replies = [looping, '{"topics": []}']
            self.run_main(str(real), str(audio8), str(out), "--fix", "loop-stop", "--inputs",
                          "real-01,real-02")
            record = json.loads((out / "real-01" / "loop-stop" / "run.json").read_text())
            self.assertEqual((record["status"], record["loops_stopped"], record["items"]), ("done", 1, 1))
            self.assertEqual(record["sources"]["lines.json"], run.sha256((real / "call-1" / "lines.json").read_bytes()))
            # The memory rule reads the whole process's peak from /usr/bin/time -l: the baseline's is under 9 GB.
            (out / "baseline.time").write_text("  12.50 real  1.00 user  0.50 sys\n  8643924528  peak memory footprint\n")
            (out / "loop-stop.time").write_text("  12.50 real\n  9100000000  peak memory footprint\n")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                scores.main(out)
            result = json.loads(output.getvalue())
            baseline, loop = result["fixes"]["baseline"], result["fixes"]["loop-stop"]
            self.assertTrue(baseline["passes"])
            self.assertEqual(baseline["completed"], 5)
            self.assertFalse(loop["passes"])
            self.assertFalse(loop["rule"]["under_memory_limit"])  # the MLX peak (7 GB here) no longer decides it
            self.assertEqual(baseline["peak_footprint_bytes"], 8643924528)
            self.assertEqual(loop["missing_inputs"], sorted(run.CELLS))
            self.assertEqual(loop["inputs_losing_items"], {"real-01": 0.5, "real-02": 1.0})
            self.assertEqual(result["passing_simplest_first"], [])
            self.assertNotIn("Speaker", output.getvalue())  # counts and digests, no transcript text
            self.assertNotIn("call-", output.getvalue())  # real calls are numbered, never named by their folders
            self.assertEqual(json.loads((out / run.REAL_INPUTS).read_text()), {"real-01": "call-1", "real-02": "call-2"})
            # A REAL with other calls would renumber them, so OUT refuses it.
            write_call(real / "call-0", "lines.json", keep_segments=True)
            for argv in ((), ("--todo",)):
                with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as error:
                    self.run_main(str(real), str(audio8), str(out), *argv)
                self.assertIn("REAL's calls differ", error.getvalue())

    def test_split_retry(self):
        text = [f"[00:00:{i:02d}] Speaker A: line {i}" for i in range(8)]
        good = json.dumps(NOTES)
        # The whole chunk and then its first half can't be read; the quarters and the second half can.
        FakeModel.replies = ["not json", "still not", good, good, good]
        model = FakeModel()
        record, notes = run.recap(text, model, ["code-merge", "split-retry"])
        self.assertEqual((record["status"], record["splits"]), ("done", 2))
        self.assertEqual([r["kind"] for r in record["replies"]],
                         ["extract", "extract-split-1", "extract-split-2", "extract-split-2", "extract-split-1"])
        asked = [prompt for prompt, _ in model.prompts]
        self.assertIn("line 0", asked[2])
        self.assertNotIn("line 2", asked[2])
        self.assertIn("line 4", asked[4])
        self.assertNotIn("line 3", asked[4])
        self.assertEqual(len(notes["topics"]), 1)  # the pieces' notes are merged like chunks'; code-merge joins repeats
        # Without the fix, or past the depth, an unreadable chunk still fails the recap.
        FakeModel.replies = ["not json"]
        self.assertEqual(run.recap(text, FakeModel(), [])[0]["status"], "failed")
        FakeModel.replies = ["bad"] * 7
        record, _ = run.recap(text, FakeModel(), ["split-retry"])
        self.assertEqual((record["status"], len(record["replies"])), ("failed", 3))
        FakeModel.replies = None

    def test_salvage(self):
        # Shaped like real-12's replies: a stray quote and a missing comma in one item, an unclosed string in
        # another, and a reply cut off inside an item.
        broken = """{
  "topics": [
    {
      "title": "好的",
      "evidence": ["L1"]
    },
    {
      "title": "架構"圖奇"架構"
      "summary": "x",
      "evidence": ["L2"]
    },
    {
      "title": "沒有結尾
      "evidence": ["L3"]
    }
  ],
  "decisions": [],
  "proposals": [
    {"text": "一行的項目", "evidence": ["L4"]},
    {
      "text": "cut off here", "evidence": ["L5\""""
        with self.assertRaises(ValueError):
            run.parse_notes(broken)
        notes, dropped = run.salvage_notes(broken)
        self.assertEqual(dropped, 3)
        self.assertEqual(notes["topics"], [{"title": "好的", "evidence": ["L1"]}])
        self.assertEqual(notes["proposals"], [{"text": "一行的項目", "evidence": ["L4"]}])
        with self.assertRaises(ValueError):
            run.salvage_notes("not json at all")
        # In a recap, salvage runs only once split-retry has nothing left to split.
        text = [f"[00:00:{i:02d}] Speaker A: line {i}" for i in range(8)]
        FakeModel.replies = [broken]
        record, notes = run.recap(text, FakeModel(), ["line-ids", "salvage"])
        self.assertEqual((record["status"], record["salvaged"], record["salvage_items_dropped"]), ("done", 1, 3))
        self.assertEqual(notes["topics"][0]["evidence"], ["00:00:00"])
        FakeModel.replies = [broken] * 3 + [json.dumps(NOTES)] * 2
        record, _ = run.recap(text, FakeModel(), ["code-merge", "split-retry", "salvage"])
        self.assertEqual([(r["kind"], bool(r.get("salvaged"))) for r in record["replies"]],
                         [("extract", False), ("extract-split-1", False), ("extract-split-2", True),
                          ("extract-split-2", False), ("extract-split-1", False)])
        FakeModel.replies = None

    def test_one_model_per_out(self):
        with tempfile.TemporaryDirectory() as temp:
            real, audio8 = make_inputs(Path(temp))
            out = Path(temp) / "out"
            FakeModel.instances = []
            self.run_main(str(real), str(audio8), str(out), "--model", "gemma4-e2b", "--inputs", "real-01")
            self.assertEqual(FakeModel.instances[-1].name, "gemma4-e2b")
            record = json.loads((out / "real-01" / "baseline" / "run.json").read_text())
            self.assertEqual((record["model_name"], record["model"]), ("gemma4-e2b", run.MODELS["gemma4-e2b"][0]))
            for other in ("qwen3.5-9b", "lfm3-1.7b"):
                with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as error:
                    self.run_main(str(real), str(audio8), str(out), "--model", other)
                self.assertIn("use another OUT", error.getvalue())
            qwen = Path(temp) / "qwen"
            self.run_main(str(real), str(audio8), str(qwen), "--inputs", "real-01")
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                self.run_main(str(real), str(audio8), str(qwen), "--model", "spark-x2.6-4b")

    def test_line_ids(self):
        self.assertIn(run.EVIDENCE_RULE, run.RULES)
        self.assertNotEqual(run.line_ids(run.RULES), run.RULES)
        self.assertIn(run.LINE_ID_RULE, run.line_ids(run.RULES_ITEM_LIMIT))
        self.assertNotIn("HH:MM:SS", run.SCHEMA_LINE_IDS)
        text = [f"[00:00:{i:02d}] Speaker A: line {i}" for i in range(0, 40, 5)]
        cited = {"topics": [{"title": "t", "summary": "s", "evidence": ["L2", "L9", "00:00:05"]}],
                 "decisions": [{"text": "d", "evidence": ["[L8]"]}],
                 "action_items": [], "proposals": [], "open_questions": []}
        FakeModel.replies = [json.dumps(cited)]
        model = FakeModel()
        record, notes = run.recap(text, model, ["line-ids"])
        prompt = model.prompts[0][0]
        self.assertIn("L1 [00:00:00] Speaker A: line 0", prompt)
        self.assertIn(run.LINE_ID_RULE, prompt)
        self.assertNotIn(run.EVIDENCE_RULE, prompt)
        # L2 and L8 map to their lines' times; L9 is past the last line and is dropped; a timestamp that starts a
        # line still counts, as without the fix.
        self.assertEqual(notes["topics"][0]["evidence"], ["00:00:05"])
        self.assertEqual(notes["decisions"][0]["evidence"], ["00:00:35"])
        self.assertEqual(record["evidence"], {"evidence_dropped": 1, "items_without_evidence": 0})
        # The loop check sees repeated line numbers too.
        self.assertIsNotNone(run.loop_start('"evidence": [' + ", ".join(['"L3"'] * 12)))
        FakeModel.replies = None

    def test_merge_and_cap(self):
        with tempfile.TemporaryDirectory() as temp:
            real, audio8 = make_inputs(Path(temp))
            out = Path(temp) / "out"
            long_lines = [f"[00:{i // 60:02d}:{i % 60:02d}] Speaker A: " + "字" * 500 for i in range(30)]
            record, _ = run.recap(long_lines, FakeModel(), ["cap-8k", "code-merge"])
            self.assertGreater(record["chunks"], 1)
            self.assertEqual([r["kind"] for r in record["replies"]], ["extract"] * record["chunks"])
            self.assertTrue(all(r["reply_tokens"] < run.CAP_TOKENS for r in record["replies"]))
            model = FakeModel()
            FakeModel.replies = ['{"topics": [' + "CAP"]
            record, notes = run.recap(long_lines[:1], model, [])
            self.assertEqual((record["status"], record["cut_at_cap"]), ("failed", 1))
            self.assertEqual(model.prompts[0][1], run.MAX_TOKENS)
            self.assertIsNone(notes)
            del out, real, audio8


if __name__ == "__main__":
    unittest.main()
