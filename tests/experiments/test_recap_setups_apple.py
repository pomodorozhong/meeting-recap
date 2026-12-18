"""Apple's on-device model as a recap candidate (#70), with the Swift helper replaced by a fake transport."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("recap_setups_apple", ROOT / "experiments/recap-setups/apple.py")
apple = importlib.util.module_from_spec(spec)
spec.loader.exec_module(apple)
recap_model = apple.recap_model

LINES = ["[00:00:00] Speaker A: 我負責測試帳號今天下午三點以前補上",
         "[00:00:05] Speaker B: 好那我中午以前補齊說明"]
REPLY = json.dumps({"topics": [{"title": "t", "summary": "s", "evidence": ["L1"]}], "decisions": [],
                    "action_items": [{"task": "測試帳號", "owner": "Speaker A", "due": "今天下午三點以前",
                                      "evidence": ["L1"]}],
                    "proposals": [], "open_questions": []}, ensure_ascii=False)


class Fake:
    """The helper's replies: `refuse` lists prompt languages refused as unsupported; `fail` counts transient
    failures to return first."""

    def __init__(self, refuse=(), fail=0, context=4096):
        self.refuse, self.fail, self.context, self.requests = set(refuse), fail, context, []

    def __call__(self, request):
        self.requests.append(request)
        if request["op"] == "info":
            return {"available": True, "availability": "available", "context_size": self.context, "os": "test"}
        if self.fail:
            self.fail -= 1
            return {"error": "ModelManagerError 1013", "kind": "unknown"}
        if request["op"] == "count":
            return {"tokens": len(request["text"])}
        language = "en" if request["prompt"].startswith("This is") else "zh"
        if language in self.refuse:
            return {"error": "Unsupported language.", "kind": "unsupportedLanguageOrLocale", "seconds": 0.0}
        return {"reply": REPLY, "reply_tokens": 50, "seconds": 0.5, "transcript_tokens": 100}


class AppleTest(unittest.TestCase):
    def test_recap_with_the_pipelines_fixes(self):
        fake = Fake()
        record, notes = apple.recap_call(LINES, apple.AppleModel(fake))
        self.assertEqual(record["status"], "done")
        self.assertEqual(notes["action_items"][0]["evidence"], ["00:00:00"])  # line-ids mapped back
        self.assertEqual(record["fix"], apple.FIX)
        self.assertNotIn("mlx_peak_bytes", record)
        generate = [r for r in fake.requests if r["op"] == "generate"]
        self.assertEqual(len(generate), 1)
        self.assertLessEqual(generate[0]["max_tokens"], 4096 - len(generate[0]["prompt"]))  # what the window has left

    def test_small_chunks(self):
        fake = Fake()
        record, _ = apple.recap_call(LINES, apple.AppleModel(fake), chunk_characters=40)
        self.assertEqual(record["chunks"], 2)
        self.assertEqual(record["chunk_characters"], 40)
        self.assertIs(recap_model.pipeline.chunks.__name__, "chunks")  # the pipeline's own chunks are put back

    def test_fallback_sends_the_english_prompt_after_a_refusal(self):
        fake = Fake(refuse={"zh"})
        record, notes = apple.recap_call(LINES, apple.AppleModel(fake, prompt="fallback"))
        self.assertEqual(record["status"], "done")
        self.assertEqual([c["prompt"] for c in record["calls"]], ["zh", "en"])
        english = [r for r in fake.requests if r["op"] == "generate"][1]["prompt"]
        self.assertTrue(english.endswith("\n".join(recap_model.number_lines(LINES))))
        self.assertNotIn("規則", english)

    def test_a_refusal_without_fallback_fails_the_recap(self):
        record, notes = apple.recap_call(LINES, apple.AppleModel(Fake(refuse={"zh"})))
        self.assertEqual(record["status"], "failed")
        self.assertIsNone(notes)
        self.assertEqual(record["generation_errors"][0]["kind"], "unsupportedLanguageOrLocale")

    def test_english_refuses_other_prompts(self):
        with self.assertRaises(ValueError):
            apple.english("請整理這段文字")
        part = recap_model.extract_prompt(["L1 x"], 2, 3, recap_model.line_ids(recap_model.RULES),
                                          recap_model.SCHEMA_LINE_IDS)
        self.assertTrue(apple.english(part).startswith("This is part 2 of 3 of a meeting transcript."))

    def test_retrying(self):
        waits = []
        transport = apple.Retrying(Fake(fail=2), sleep=waits.append)
        self.assertEqual(transport({"op": "count", "text": "abc"}), {"tokens": 3})
        self.assertEqual((waits, len(transport.retries)), ([2, 4], 2))

    def test_step3_lines_must_match(self):
        with tempfile.TemporaryDirectory() as folder:
            call = Path(folder)
            for setup, lines in (("a", LINES), ("b", LINES)):
                (call / "recaps" / setup).mkdir(parents=True)
                (call / "recaps" / setup / "lines.json").write_text(json.dumps(lines), encoding="utf-8")
            self.assertEqual(apple.step3_lines(call), LINES)
            (call / "recaps" / "b" / "lines.json").write_text(json.dumps(LINES[:1]), encoding="utf-8")
            with self.assertRaises(ValueError):
                apple.step3_lines(call)


if __name__ == "__main__":
    unittest.main()
