"""The recognizer-candidate rule (#112, #113) on made-up runs, with the speaker scoring replaced."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "experiments/synthetic-call"))
import score_recognizer as recognizer
from collection import SCRIPTS, digest, load


def asr(words, text="文字"):
    return {"text": text, "segments": [{"text": text, "words": [{"word": w, "start": s, "end": e}
                                                                   for w, s, e in words]}]}


class WordTimes(unittest.TestCase):
    def test_counts_each_kind_of_bad_time(self):
        times = recognizer.word_times(asr([("a", 0, 1), ("b", 2, 1.5), ("c", 1, 1.2), (" ", 3, 4)]))
        self.assertEqual(times, {"words": 3, "untimed": 0, "ends_before_start": 1, "starts_before_previous": 1})
        untimed = asr([("a", 0, 1)])
        untimed["segments"][0]["words"].append({"word": "b"})
        self.assertEqual(recognizer.word_times(untimed)["untimed"], 1)

    def test_chinese_form_counts_simplified_and_traditional_characters(self):
        from opencc import OpenCC

        form = recognizer.chinese_form("我们們 OK", OpenCC("t2s").convert, OpenCC("s2t").convert)
        self.assertEqual(form, {"cjk_characters": 3, "simplified_only": 1, "traditional_only": 1})


class Rule(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fixtures, self.collection, self.run = (self.root / n for n in ("fixtures", "collection", "run"))
        for name in SCRIPTS:
            for folder in (self.fixtures, self.collection, self.run):
                (folder / name).mkdir(parents=True)
            (self.fixtures / name / "call.wav").write_bytes(name.encode())
            (self.collection / name / "who.json").write_text(json.dumps({"segments": []}))
            (self.collection / name / "turbo.json").write_text("{}")
            payload = {**asr([("字", 0, 1)]), "audio_sha256": digest(self.fixtures / name / "call.wav"),
                       "peak_memory_gb": 4.0, "elapsed_seconds": 1.5}
            (self.run / name / "asr.json").write_text(json.dumps(payload))

    def judge(self, zh, en, candidate=990, turbo=995):
        scores = self.root / "scores.json"
        scores.write_text(json.dumps({"groups": {"zh": {"rate": zh}, "en": {"rate": en}}}))

        def delivered(source, payload, segments):
            return {"aligned": 1000, "agree": turbo if payload == {} else candidate}

        with patch.object(recognizer, "delivered", delivered):
            return recognizer.score(self.fixtures, self.collection, self.run, scores)

    def test_lower_error_in_one_language_passes(self):
        report = self.judge(0.0285, 0.0100)
        self.assertTrue(report["passes"], report["rule"])
        self.assertEqual(report["decode_seconds"], 1.5 * len(SCRIPTS))
        self.assertEqual(report["chinese_form"]["cjk_characters"],
                         2 * sum(load(path).get("language", "zh") == "zh" for path in SCRIPTS.values()))

    def test_each_part_of_the_rule_can_fail_it(self):
        self.assertFalse(self.judge(0.0286, 0.0060)["rule"]["lower_error"])
        self.assertFalse(self.judge(0.02, 0.0, candidate=984)["rule"]["speakers"])
        self.assertTrue(self.judge(0.02, 0.0, candidate=985)["rule"]["speakers"])
        payload = json.loads((self.run / "script" / "asr.json").read_text())
        payload["peak_memory_gb"] = 9.0
        (self.run / "script" / "asr.json").write_text(json.dumps(payload))
        self.assertFalse(self.judge(0.02, 0.0)["rule"]["memory"])

    def test_a_run_of_other_audio_is_refused(self):
        payload = json.loads((self.run / "handoff" / "asr.json").read_text())
        payload["audio_sha256"] = "other"
        (self.run / "handoff" / "asr.json").write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError, "handoff"):
            self.judge(0.02, 0.0)


if __name__ == "__main__":
    unittest.main()
