"""Qwen3-ASR's runner (#113) with the package replaced by a fake: pins, refusals and the asr.json shape."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("qwen3_asr_run", ROOT / "experiments/qwen3-asr/run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)


def result(language="Chinese"):
    chunks = [{"text": "我們 review 一下", "start": 0.0, "end": 30.0, "language": language, "finish_reason": "stop",
               "truncated": False, "generated_tokens": 9, "max_new_tokens": 100},
              {"text": "好。", "start": 30.0, "end": 31.0, "language": language, "finish_reason": "stop",
               "truncated": False, "generated_tokens": 2, "max_new_tokens": 10}]
    words = [{"text": "我", "start": 0.1, "end": 0.2}, {"text": "們", "start": 0.2, "end": 0.3},
             {"text": "review", "start": 0.3, "end": 0.6}, {"text": "好", "start": 30.1, "end": 30.3}]
    return SimpleNamespace(text="我們 review 一下好。", language=language, chunks=chunks, segments=words)


class Report(unittest.TestCase):
    def test_words_go_under_the_chunk_they_start_in_with_whisper_spacing(self):
        report = run.report(result(), "declared", "zh")
        self.assertEqual(report["text"], "我們 review 一下好。")
        self.assertEqual([[w["word"] for w in s["words"]] for s in report["segments"]],
                         [["我", "們", " review"], ["好"]])
        self.assertEqual(report["settings"]["language"], "Chinese")
        self.assertIsNone(run.report(result(), "auto", "zh")["settings"]["language"])

    def test_the_output_attaches_with_the_pipelines_own_step(self):
        sys.path.insert(0, str(ROOT / "experiments/pipelines/whisper-sortformer"))
        try:
            import pipeline
        finally:
            sys.path.pop(0)
        report = run.report(result(), "declared", "zh")
        segments = [{"speaker_id": "a", "start_seconds": 0, "end_seconds": 10},
                    {"speaker_id": "b", "start_seconds": 29, "end_seconds": 32}]
        turns = pipeline.attach(report, segments)
        self.assertEqual([(t["speaker_id"], t["text"]) for t in turns], [("a", "我們 review"), ("b", "好")])


class Runner(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_a_snapshot_at_another_revision_is_refused(self):
        download = Mock(return_value="/cache/snapshots/main")
        with patch.dict(sys.modules, {"huggingface_hub": SimpleNamespace(snapshot_download=download)}):
            with self.assertRaisesRegex(ValueError, "does not match"):
                run.snapshot(run.MODEL)
        download.assert_called_once_with(run.MODEL["repository"], revision=run.MODEL["revision"],
                                         allow_patterns=run.PATTERNS)

    def test_fixtures_that_differ_from_the_audio8_hashes_are_refused_before_loading(self):
        fixtures = self.root / "fixtures"
        for name in run.SCRIPTS:
            (fixtures / name).mkdir(parents=True)
            (fixtures / name / "call.wav").write_bytes(b"not the call")
        with patch.dict(sys.modules, {"mlx_qwen3_asr": None}):
            with self.assertRaisesRegex(ValueError, "Audio8 collection's hashes"):
                run.transcribe(fixtures, self.root / "runs", "declared")
        self.assertFalse((self.root / "runs").exists())

    def test_each_call_is_transcribed_once_with_its_declared_language(self):
        import numpy as np

        fixtures, runs = self.root / "fixtures", self.root / "runs"
        for name in run.SCRIPTS:
            (fixtures / name).mkdir(parents=True)
            (fixtures / name / "call.wav").write_bytes(name.encode())
        transcribe = Mock(side_effect=lambda audio, **options: result(options["language"] or "Chinese"))
        fakes = {"mlx.core": SimpleNamespace(reset_peak_memory=Mock(), get_peak_memory=lambda: 3e9,
                                             set_cache_limit=Mock()),
                 "soundfile": SimpleNamespace(read=lambda path, dtype: (np.zeros(16000, "float32"), 16000)),
                 "mlx_qwen3_asr": SimpleNamespace(ForcedAligner=Mock(), transcribe=transcribe)}
        fakes["mlx"] = SimpleNamespace(core=fakes["mlx.core"])
        with patch.object(run, "verify"), patch.object(run, "snapshot", side_effect=lambda pin: pin["revision"]), \
                patch.dict(sys.modules, fakes), contextlib.redirect_stdout(io.StringIO()):
            run.transcribe(fixtures, runs, "declared")
            run.transcribe(fixtures, runs, "declared")
        self.assertEqual(transcribe.call_count, len(run.SCRIPTS))
        languages = {json.loads((run.SYNTHETIC / script).read_text()).get("language", "zh")
                     for script in run.SCRIPTS.values()}
        self.assertEqual(languages, {"zh", "en"})
        for name, script in run.SCRIPTS.items():
            saved = json.loads((runs / name / "asr.json").read_text())
            expected = run.LANGUAGES[json.loads((run.SYNTHETIC / script).read_text()).get("language", "zh")]
            self.assertEqual(saved["settings"]["language"], expected)
            self.assertEqual(saved["audio_sha256"], hashlib.sha256(name.encode()).hexdigest())
            self.assertEqual(saved["model"], run.MODEL)
            self.assertEqual(saved["peak_memory_gb"], 3.0)
            self.assertEqual(saved["mlx_cache_limit_bytes"], run.MLX_CACHE_LIMIT_BYTES)
        self.assertEqual(transcribe.call_args.kwargs["model"], run.MODEL["revision"])
        fakes["mlx.core"].set_cache_limit.assert_called_once_with(run.MLX_CACHE_LIMIT_BYTES)

    def test_the_smaller_model_is_loaded_and_recorded_when_chosen(self):
        import numpy as np

        fixtures, runs = self.root / "fixtures", self.root / "runs"
        transcribe = Mock(side_effect=lambda audio, **options: result())
        fakes = {"mlx.core": SimpleNamespace(reset_peak_memory=Mock(), get_peak_memory=lambda: 1e9,
                                             set_cache_limit=Mock()),
                 "soundfile": SimpleNamespace(read=lambda path, dtype: (np.zeros(16000, "float32"), 16000)),
                 "mlx_qwen3_asr": SimpleNamespace(ForcedAligner=Mock(), transcribe=transcribe)}
        fakes["mlx"] = SimpleNamespace(core=fakes["mlx.core"])
        with patch.object(run, "verify"), patch.object(run, "digest", return_value="0"), \
                patch.object(run, "snapshot", side_effect=lambda pin: pin["revision"]), \
                patch.dict(sys.modules, fakes), contextlib.redirect_stdout(io.StringIO()):
            run.transcribe(fixtures, runs, "auto", "0.6b")
        self.assertEqual(transcribe.call_args.kwargs["model"], run.MODELS["0.6b"]["revision"])
        saved = json.loads((runs / "script" / "asr.json").read_text())
        self.assertEqual(saved["model"]["repository"], "Qwen/Qwen3-ASR-0.6B")
        self.assertEqual(run.MODEL, run.MODELS["1.7b"])


class Memory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("qwen3_asr_memory", ROOT / "experiments/qwen3-asr/memory.py")
        cls.memory = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"run": run}):
            spec.loader.exec_module(cls.memory)

    def save(self, folder, footprint, mlx_peak, done=True):
        folder.mkdir()
        report = {**run.report(result(), "auto", "zh"), "audio_seconds": 960.0, "elapsed_seconds": 44.5,
                  "peak_memory_gb": mlx_peak}
        (folder / "asr.json").write_text(json.dumps(report))
        (folder / "time.txt").write_text(f"  111  maximum resident set size\n  {footprint}  peak memory footprint\n")
        if done:
            (folder / "done").touch()

    def test_the_peak_is_the_larger_of_footprint_and_mlx_and_no_text_is_printed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.save(root / "10", 4_100_000_000, 4.5)
            self.save(root / "2", 5_850_000_000, 5.25)
            self.save(root / "3", 1, 1, done=False)
            header, *lines = self.memory.summary(root).split("\n")
        rows = [dict(zip(header.split("\t"), line.split("\t"))) for line in lines]
        self.assertEqual([(r["recording"], r["peak_gb"]) for r in rows], [("2", "5.85"), ("10", "4.5")])
        self.assertNotIn("review", "".join(lines))

    def test_the_aligner_loads_with_no_cache_of_freed_buffers(self):
        calls = Mock()
        self.memory.load_aligner_first(calls.mx, calls.aligner)
        self.assertEqual([c[0] for c in calls.mock_calls],
                         ["mx.set_cache_limit", "aligner._ensure_loaded", "mx.clear_cache"])
        calls.mx.set_cache_limit.assert_called_once_with(0)

    def test_a_time_report_without_a_footprint_is_refused(self):
        with self.assertRaisesRegex(ValueError, "footprint"):
            self.memory.footprint_gb("  111  maximum resident set size")


if __name__ == "__main__":
    unittest.main()
