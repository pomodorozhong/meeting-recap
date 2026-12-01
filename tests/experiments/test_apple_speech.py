"""Apple SpeechTranscriber's runner (#112) with the Swift recognizer replaced by a fake: refusals, locales, the word
shape, the memory figures and the asr.json shape."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("apple_speech_run", ROOT / "experiments/apple-speech/run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)


def raw(locale="zh-TW"):
    """The Swift recognizer's output for a short Mandarin call: runs with trailing spaces and timed punctuation."""
    return {"locale": locale, "elapsed_seconds": 1.5, "segments": [
        {"start": 0.0, "end": 2.0, "text": "我們 review 一下， ", "words": [
            {"word": "我", "start": 0.0, "end": 0.2}, {"word": "們 ", "start": 0.2, "end": 0.4},
            {"word": "review", "start": 0.4, "end": 0.9}, {"word": " ", "start": 0.9, "end": 1.0},
            {"word": "一下", "start": 1.0, "end": 1.4}, {"word": "，", "start": 1.4, "end": 2.0}]},
        {"start": 30.0, "end": 31.0, "text": "好。", "words": [
            {"word": "好", "start": 30.1, "end": 30.3}, {"word": "。", "start": 30.3, "end": 31.0}]}]}


class Report(unittest.TestCase):
    def test_punctuation_joins_the_word_before_and_latin_words_get_whispers_space(self):
        report = run.report(raw(), "zh")
        self.assertEqual(report["text"], "我們 review 一下，好。")
        self.assertEqual([[w["word"] for w in s["words"]] for s in report["segments"]],
                         [["我", "們", " review", "一下，"], ["好。"]])
        self.assertEqual(report["segments"][0]["words"][3], {"word": "一下，", "start": 1.0, "end": 1.4})

    def test_a_result_that_is_only_punctuation_is_left_out(self):
        lone = raw()
        lone["segments"].append({"start": 31.0, "end": 31.5, "text": " 。 ", "words": [
            {"word": "。", "start": 31.0, "end": 31.5}]})
        report = run.report(lone, "zh")
        self.assertEqual(len(report["segments"]), 2)
        self.assertEqual(report["text"], "我們 review 一下，好。")

    def test_english_results_are_joined_with_a_space(self):
        english = {"segments": [{"start": 0, "end": 1, "text": "This is it.  ", "words": []},
                                {"start": 1, "end": 2, "text": "Yes.", "words": []}]}
        self.assertEqual(run.report(english, "en")["text"], "This is it. Yes.")

    def test_the_output_attaches_with_the_pipelines_own_step(self):
        sys.path.insert(0, str(ROOT / "experiments/pipelines/whisper-sortformer"))
        try:
            import pipeline
        finally:
            sys.path.pop(0)
        segments = [{"speaker_id": "a", "start_seconds": 0, "end_seconds": 10},
                    {"speaker_id": "b", "start_seconds": 29, "end_seconds": 32}]
        turns = pipeline.attach(run.report(raw(), "zh"), segments)
        self.assertEqual([(t["speaker_id"], t["text"]) for t in turns], [("a", "我們 review一下，"), ("b", "好。")])


class Runner(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def fixtures(self):
        fixtures = self.root / "fixtures"
        for index, name in enumerate(run.SCRIPTS):
            (fixtures / name).mkdir(parents=True)
            with wave.open(str(fixtures / name / "call.wav"), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(16000)
                audio.writeframes(b"\0\0" * 16000 * (index + 1))
        return fixtures

    def test_fixtures_that_differ_from_the_audio8_hashes_are_refused_before_running(self):
        with self.assertRaisesRegex(ValueError, "Audio8 collection's hashes"):
            run.transcribe(self.fixtures(), self.root / "runs", "declared", binary=self.root / "missing")
        self.assertFalse((self.root / "runs").exists())

    def test_a_missing_recognizer_asks_for_setup(self):
        with patch.object(run, "verify"), self.assertRaisesRegex(FileNotFoundError, "setup.sh"):
            run.transcribe(self.fixtures(), self.root / "runs", "declared", binary=self.root / "missing")

    def test_the_model_version_comes_from_each_locales_asset(self):
        for name, specifier, version in (("a", run.MODELS["zh-TW"], "1.2.3"), ("b", run.MODELS["en-US"], "4.5.6"),
                                         ("c", "com.apple.speech.asr.language.identification", "0.0.4")):
            (self.root / f"{name}.asset").mkdir()
            (self.root / f"{name}.asset/Info.plist").write_bytes(plistlib.dumps(
                {"MobileAssetProperties": {"AssetSpecifier": specifier, "AssetVersion": version}}))
        self.assertEqual(run.model_versions(self.root), {"zh-TW": "1.2.3", "en-US": "4.5.6"})

    def test_a_failed_recognizer_stops_the_run(self):
        fake = self.root / "fail.sh"
        fake.write_text("#!/bin/sh\necho 'zh-TW model is not installed' >&2\nexit 2\n")
        fake.chmod(0o755)
        with self.assertRaisesRegex(RuntimeError, "not installed"):
            run.measure([str(fake)])

    def test_each_call_runs_once_in_its_locale_and_records_memory_and_versions(self):
        fixtures, runs, binary = self.fixtures(), self.root / "runs", self.root / "AppleSpeech"
        binary.touch()
        calls = []

        def measure(command):
            calls.append(command)
            return raw(command[2]), 30_000_000, {101: 90_000_000}

        with patch.object(run, "verify"), patch.object(run, "measure", side_effect=measure), \
                patch.object(run, "services", return_value=set()), \
                patch.object(run, "model_versions", return_value={"zh-TW": "z1", "en-US": "e1"}), \
                contextlib.redirect_stdout(io.StringIO()):
            run.transcribe(fixtures, runs, "declared", binary=binary)
            run.transcribe(fixtures, runs, "declared", binary=binary)
            run.transcribe(fixtures, self.root / "fixed", "zh-TW", binary=binary)
        self.assertEqual(len(calls), 2 * len(run.SCRIPTS))
        for index, (name, script) in enumerate(run.SCRIPTS.items()):
            language = json.loads((run.SYNTHETIC / script).read_text()).get("language", "zh")
            saved = json.loads((runs / name / "asr.json").read_text())
            self.assertEqual(saved["model"]["locale"], run.DECLARED[language])
            self.assertEqual(saved["model"]["version"], {"zh": "z1", "en": "e1"}[language])
            self.assertEqual(saved["audio_sha256"], hashlib.sha256(
                (fixtures / name / "call.wav").read_bytes()).hexdigest())
            self.assertEqual(saved["audio_seconds"], float(index + 1))
            self.assertEqual((saved["client_peak_gb"], saved["service_peak_gb"], saved["peak_memory_gb"]),
                             (0.03, 0.09, 0.12))
            fixed = json.loads((self.root / "fixed" / name / "asr.json").read_text())
            self.assertEqual((fixed["model"]["locale"], fixed["settings"]["locale_id"]), ("zh-TW", "zh-TW"))
        self.assertEqual({tuple(c[2:]) for c in calls}, {("zh-TW",), ("en-US",)})


if __name__ == "__main__":
    unittest.main()
