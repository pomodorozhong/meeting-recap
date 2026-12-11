"""The per-voice check finds English terms in Mandarin lines and adds up each voice's results."""
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

from opencc import OpenCC

HERE = Path(__file__).resolve().parents[2] / "experiments/synthetic-call"
sys.path.insert(0, str(HERE))
import check_voice_turns as turns
from collection import SCRIPTS


class VoiceTurns(unittest.TestCase):
    def test_voice_decodes_only_that_voices_turns(self):
        script = json.loads(SCRIPTS["stocktake"].read_text(encoding="utf-8"))
        decoded = []
        whisper = types.SimpleNamespace(transcribe=lambda path, **kwargs: decoded.append(path) or {"text": ""})
        hub = types.SimpleNamespace(snapshot_download=lambda **kwargs: "model")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(sys.modules, {"mlx_whisper": whisper, "huggingface_hub": hub}):
            call = Path(tmp) / "stocktake"
            call.mkdir()
            (call / "manifest.json").write_text(json.dumps({"speakers": script["speakers"]}))
            report = turns.check(Path(tmp), voice="ryan")
            self.assertEqual((decoded, report["turns"], report["voice"]), ([], [], "ryan"))
            report = turns.check(Path(tmp), voice=script["speakers"]["A"]["voice"])
        self.assertEqual(len(decoded), len(script["turns"]))
        self.assertEqual(len(report["turns"]), len(script["turns"]))

    def test_context_prompts_with_the_turns_before_but_never_the_turn_itself(self):
        script = json.loads(SCRIPTS["stocktake"].read_text(encoding="utf-8"))
        prompts = []
        whisper = types.SimpleNamespace(transcribe=lambda path, **kwargs: prompts.append(kwargs["initial_prompt"])
                                        or {"text": ""})
        hub = types.SimpleNamespace(snapshot_download=lambda **kwargs: "model")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(sys.modules, {"mlx_whisper": whisper, "huggingface_hub": hub}):
            call = Path(tmp) / "stocktake"
            call.mkdir()
            (call / "manifest.json").write_text(json.dumps({"speakers": script["speakers"]}))
            report = turns.check(Path(tmp), context=2)
            self.assertEqual(report["settings"]["context_turns"], 2)
            self.assertIsNone(prompts[0])
            simplify = OpenCC("t2s").convert
            self.assertEqual(prompts[3], simplify(" ".join(t["text"] for t in script["turns"][1:3])))
            for number, prompt in enumerate(prompts[1:], 2):
                self.assertNotIn(simplify(script["turns"][number - 1]["text"]), prompt)
            prompts.clear()
            turns.check(Path(tmp))
        self.assertEqual(set(prompts), {None})

    def test_mandarin_spellings_of_the_same_speech_match(self):
        normalize = turns.scorers()
        for text, decoded in (("六百二乘四十五，一個月是兩萬七千九。", "620乘45,一个月是27,900。"),
                              ("又超過百分之九十", "又超过90%"),
                              ("直接把洩漏修掉", "直接把泄露修掉"),
                              ("四十五個帳號", "45个账号"),
                              ("一萬零五十", "10050"),
                              ("一萬零一十", "10010"),
                              ("十五", "15"),
                              ("百分之九十點五", "90.5%"),
                              ("百分之九十", "90％")):
            self.assertEqual(turns.score_turn(normalize, "zh", text, decoded)[0], 0, text)
        self.assertEqual(normalize["zh"]("萬一他沒來"), list("万一他没来"))
        self.assertEqual(normalize["zh"]("一百二十個"), list("一百二十个"))

    def test_terms_are_the_latin_words_of_a_line(self):
        self.assertEqual(turns.english_terms("等一下，timeout 的原因已經找到了嗎？"), ["timeout"])
        self.assertEqual(turns.english_terms("先接 USB，再看 API 的 log。"), ["USB", "API", "log"])
        self.assertEqual(turns.english_terms("沒有英文"), [])
        self.assertEqual(turns.english_terms("先看 log，再把 log 傳上來"), ["log", "log"])

    def test_terms_are_heard_as_whole_words_ignoring_case_spaces_and_hyphens(self):
        for decoded in ("等一下,Time Out的原因", "TIMEOUT", "time-out 的原因"):
            self.assertTrue(turns.heard("timeout", decoded), decoded)
        for decoded in ("Time Mode的原因", "timeouts", "KaiNyodo", "超時"):
            self.assertFalse(turns.heard("timeout", decoded), decoded)
        self.assertTrue(turns.heard("log", "昨晚的Log匯出"))
        self.assertTrue(turns.heard("login", "第一个是login page的bug"))
        self.assertTrue(turns.heard("team", "Demo给Product Team。"))
        self.assertTrue(turns.heard("multi-stage", "先改成Multi Stage Build"))
        self.assertFalse(turns.heard("unit", "包含写Unitest"))
        self.assertFalse(turns.heard("log", "logbook"))

    def test_voices_add_up_by_language(self):
        voices = turns.summarize([
            {"voice": "a", "language": "zh", "errors": 1, "units": 10,
             "terms": [["log", True], ["API", False], ["log", False]]},
            {"voice": "a", "language": "zh", "errors": 0, "units": 10, "terms": []},
            {"voice": "a", "language": "en", "errors": 2, "units": 8, "terms": []},
            {"voice": "b", "language": "en", "errors": 0, "units": 5, "terms": []},
        ])
        self.assertEqual((voices["a"]["terms_heard"], voices["a"]["terms"]), (1, 3))
        self.assertAlmostEqual(voices["a"]["zh_cer"], 0.05)
        self.assertAlmostEqual(voices["a"]["en_wer"], 0.25)
        self.assertIsNone(voices["b"]["zh_cer"])
        self.assertEqual(voices["b"]["en_wer"], 0.0)


if __name__ == "__main__":
    unittest.main()
