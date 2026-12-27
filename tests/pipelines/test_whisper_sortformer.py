"""The whisper-sortformer pipeline on generated data, with the model stages replaced by fakes."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments/pipelines/whisper-sortformer"))

import keep_models  # noqa: E402
import pins  # noqa: E402
import pipeline  # noqa: E402
import recap  # noqa: E402


def segs(*rows):
    return [{"speaker_id": s, "start_seconds": a, "end_seconds": b} for s, a, b in rows]


def asr(*words):
    return {"segments": [{"text": "".join(w for w, _, _ in words), "start": 0, "end": 10,
                          "words": [{"word": w, "start": a, "end": b} for w, a, b in words]}]}


class Attach(unittest.TestCase):
    def test_optional_asr_boundaries_survive_render_and_speaker_rename(self):
        speech = {"segments": [*asr(("One.", 0, 1))["segments"], *asr((" Two.", 1.1, 2))["segments"]]}
        for enabled, expected in [(False, 1), (True, 2)]:
            turns = pipeline.attach(speech, segs(("x", 0, 2)), keep_segments=enabled)
            rendered = pipeline.named_turns(turns, {"x":"Renamed"})
            self.assertEqual(len(rendered), expected)
            self.assertEqual(" ".join(t["text"] for t in rendered), "One. Two.")

    def test_words_take_the_overlapping_label_and_join_into_turns(self):
        turns = pipeline.attach(asr(("<|zh|>我", 0.0, 0.3), ("們", 0.3, 0.6), (" deploy", 0.6, 1.0),
                                    ("好", 1.2, 1.5), ("的", 1.5, 1.8)),
                                segs(("S1", 0.0, 1.05), ("S2", 1.1, 2.0)))
        self.assertEqual([(t["speaker_id"], t["text"], t["start_seconds"], t["end_seconds"]) for t in turns],
                         [("S1", "我們 deploy", 0.0, 1.0), ("S2", "好的", 1.2, 1.8)])

    def test_a_long_silence_splits_one_speakers_words(self):
        turns = pipeline.attach(asr(("嗯", 0.0, 0.2), ("對", 3.0, 3.2)), segs(("S1", 0.0, 4.0)))
        self.assertEqual(len(turns), 2)

    def test_words_outside_any_segment_are_unassigned(self):
        turns = pipeline.attach(asr(("嗯", 10.0, 10.2)), segs(("S1", 0.0, 1.0)))
        self.assertEqual(turns[0]["speaker_id"], pipeline.UNASSIGNED)

    def test_zero_length_words_join_a_neighbour(self):
        turns = pipeline.attach(asr(("好", 0.0, 0.2), ("。", 0.2, 0.2), ("呢", 5.0, 5.0), ("你", 5.0, 5.3)),
                                segs(("S1", 0.0, 1.0), ("S2", 4.9, 6.0)))
        self.assertEqual([(t["speaker_id"], t["text"]) for t in turns], [("S1", "好。"), ("S2", "呢你")])

    def test_who_output_becomes_sorted_segments(self):
        raw = {"load_seconds": 0.3, "segments": [{"speaker_id": "Who_1", "start_seconds": 2, "end_seconds": 3},
                                                 {"speaker_id": "Who_0", "start_seconds": 0, "end_seconds": 1}]}
        self.assertEqual(pipeline.who_segments(raw), segs(("Who_0", 0.0, 1.0), ("Who_1", 2.0, 3.0)))

    def test_text_without_word_times_is_refused(self):
        with self.assertRaises(ValueError):
            pipeline.attach({"segments": [{"text": "你好", "start": 0, "end": 1, "words": []}]}, [])

    def test_punctuation_without_word_times_is_skipped(self):
        stray = {"segments": [{"text": ".", "start": 4196.04, "end": 4195.68, "words": []},
                              {"text": "，", "start": 5, "end": 5, "words": []}]}
        self.assertEqual(pipeline.attach(stray, []), [])

    def test_sortformer_output_becomes_sorted_segments(self):
        raw = {"segments": [{"speaker": "Speaker 1", "startTimeSeconds": 2, "endTimeSeconds": 3},
                            {"speaker": "Speaker 0", "startTimeSeconds": 0, "endTimeSeconds": 1}]}
        self.assertEqual(pipeline.sortformer_segments(raw), segs(("Speaker_0", 0.0, 1.0), ("Speaker_1", 2.0, 3.0)))


class Speakers(unittest.TestCase):
    turns = [{"speaker_id": "S2", "start_seconds": 0, "end_seconds": 1, "text": "我們"},
             {"speaker_id": "S1", "start_seconds": 1.2, "end_seconds": 2, "text": "OK"},
             {"speaker_id": "S3", "start_seconds": 2.5, "end_seconds": 3, "text": "deploy"},
             {"speaker_id": pipeline.UNASSIGNED, "start_seconds": 9, "end_seconds": 9.5, "text": "嗯"}]

    def test_defaults_follow_first_appearance(self):
        self.assertEqual(pipeline.default_speakers(self.turns)["labels"],
                         {"S2": "Speaker A", "S1": "Speaker B", "S3": "Speaker C",
                          pipeline.UNASSIGNED: "Unknown speaker"})

    def test_renaming_and_merging(self):
        labels = {"S2": "Speaker A", "S1": "Host", "S3": "Host", pipeline.UNASSIGNED: "Unknown speaker"}
        named = pipeline.named_turns(self.turns, labels)
        self.assertEqual([(t["speaker"], t["text"]) for t in named],
                         [("Speaker A", "我們"), ("Host", "OK deploy"), ("Unknown speaker", "嗯")])

    def test_a_mapping_must_name_every_label(self):
        with self.assertRaises(ValueError):
            pipeline.check_speakers({"labels": {"S1": "A"}}, self.turns)
        with self.assertRaises(ValueError):
            pipeline.check_speakers({"labels": {"S1": " ", "S2": "A", "S3": "B", pipeline.UNASSIGNED: "?"}},
                                    self.turns)

    def test_markdown_has_timestamps_and_names(self):
        named = pipeline.named_turns(self.turns[:2], {"S2": "Speaker A", "S1": "Speaker B"})
        text = pipeline.transcript_markdown(named, 3725)
        self.assertIn("- Duration: 01:02:05", text)
        self.assertIn("**[00:00:01] Speaker B:** OK", text)


class Summary(unittest.TestCase):
    lines = ["[00:00:05] Speaker A: 我們週五 demo", "[00:01:10] Speaker B: 好，就這樣決定"]

    def test_chunks_never_split_a_line(self):
        parts = pipeline.chunks(["a" * 40] * 5, size=100)
        self.assertEqual([len(p) for p in parts], [2, 2, 1])

    def test_notes_are_parsed_from_a_fenced_reply(self):
        notes = pipeline.parse_notes('好的：\n```json\n{"decisions": [{"text": "週五 demo", '
                                     '"evidence": ["00:01:10"]}], "topics": "bad"}\n```')
        self.assertEqual(notes["decisions"][0]["text"], "週五 demo")
        self.assertEqual(notes["topics"], [])

    def test_a_reply_without_json_is_refused(self):
        with self.assertRaises(ValueError):
            pipeline.parse_notes("沒有")

    def test_evidence_must_start_a_transcript_line(self):
        notes = pipeline.parse_notes(json.dumps({"decisions": [{"text": "x", "evidence": ["00:01:10", "00:09:99"]}],
                                                 "action_items": [{"task": "y", "evidence": []}]}))
        checks = pipeline.check_evidence(notes, self.lines)
        self.assertEqual(checks, {"evidence_dropped": 1, "items_without_evidence": 1})
        text = pipeline.summary_markdown(notes)
        self.assertIn("- x (00:01:10)", text)
        self.assertIn("- y — owner: unknown; due: unknown (no supporting timestamp)", text)
        self.assertIn("## Proposals (not decided)", text)


ASR = asr(("我們", 0.2, 0.6), ("週五", 0.6, 1.0), (" demo", 1.0, 1.4), ("好", 2.0, 2.2), ("的", 2.2, 2.4))
SORTFORMER = {"segments": [{"speaker": "Speaker 0", "startTimeSeconds": 0.0, "endTimeSeconds": 1.5},
                           {"speaker": "Speaker 1", "startTimeSeconds": 1.8, "endTimeSeconds": 2.6}]}
NOTES = {"topics": [{"title": "Demo", "summary": "週五 demo", "evidence": ["00:00:00"]}],
         "decisions": [], "action_items": [], "proposals": [], "open_questions": []}


@unittest.skipUnless(shutil.which("ffmpeg") and Path("/usr/bin/time").exists(), "requires ffmpeg and /usr/bin/time")
class Runs(unittest.TestCase):
    """End-to-end runs with the model processes replaced, checking assembly, failures, and kept outputs."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.audio = self.root / "call.m4a"
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440:d=3",
                        str(self.audio)], check=True)
        self.out = self.root / "out"
        self.failing = set()

    def tearDown(self):
        self.directory.cleanup()

    def fake_python_stage(self, out, name, script, *args):
        if name in self.failing:
            raise recap.StageError(f"exited with code 1; last lines of logs/{name}.log:\n  boom")
        target = Path(args[1])
        if name == "asr":
            target.write_text(json.dumps({**ASR, "language": args[2], "variant": args[3], "mlx_peak_bytes": 1}))
        else:
            reply = json.dumps(NOTES, ensure_ascii=False)
            target.write_text(json.dumps({"status": "done", "notes": NOTES, "mlx_peak_bytes": 2,
                                          "evidence": {"evidence_dropped": 0, "items_without_evidence": 0},
                                          "replies": [{"reply": reply}]}))
        return {"wall_seconds": 0.1}

    def fake_diarize(self, out, diarizer="who"):
        if "diarize" in self.failing:
            raise recap.StageError("Sortformer wrote no output")
        (out / recap.RAW_DIARIZATION[diarizer]).write_text(json.dumps(SORTFORMER))
        (out / "diarization.json").write_text(json.dumps(pipeline.sortformer_segments(SORTFORMER)))
        return {}

    def fake_check_weights(self, diarizer):
        if "weights" in self.failing:
            raise ValueError(f"the {diarizer} weights have SHA-256 other, not the pinned one")
        return f"{diarizer}-digest"

    def main(self, *argv):
        with mock.patch.object(recap, "python_stage", self.fake_python_stage), \
             mock.patch.object(recap, "diarize", self.fake_diarize), \
             mock.patch.object(recap.pins, "check_weights", self.fake_check_weights), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return recap.main(list(argv))

    def stages(self):
        return json.loads((self.out / "stages.json").read_text())

    def test_a_run_writes_every_artifact(self):
        self.assertEqual(self.main("run", str(self.audio), str(self.out)), 0)
        for name in ("audio.wav", "asr.json", "diarization.json", "turns.json", "speakers.json", "transcript.md",
                     "summary.json", "summary.md", "run.json"):
            self.assertTrue((self.out / name).exists(), name)
        self.assertIn("**[00:00:00] Speaker A:** 我們週五 demo", (self.out / "transcript.md").read_text())
        self.assertIn("**[00:00:02] Speaker B:** 好的", (self.out / "transcript.md").read_text())
        self.assertIn("- **Demo**: 週五 demo (00:00:00)", (self.out / "summary.md").read_text())
        self.assertTrue(all(s["status"] == "completed" for k, s in self.stages().items() if k not in ("total", "peaks")))
        self.assertIn("wall_seconds", self.stages()["convert"])
        saved = json.loads((self.out / "summary.json").read_text())
        self.assertEqual(saved["checks"], {"evidence_dropped": 0, "items_without_evidence": 0})
        self.assertEqual(saved["notes"]["topics"][0]["title"], "Demo")
        self.assertFalse(any(p.name.startswith(".") for p in self.out.iterdir()), "partial files left behind")

    def test_a_language_warning_is_printed_and_recorded_but_changes_nothing_else(self):
        warning = "the recording sounds like English (5 of 5 windows), but --language zh was given"
        plain = self.fake_python_stage

        def warned(out, name, script, *args):
            stats = plain(out, name, script, *args)
            if name == "asr":
                target = Path(args[1])
                data = json.loads(target.read_text())
                target.write_text(json.dumps({**data, "language_check": {"warning": warning}}))
            return stats

        errors = io.StringIO()
        with mock.patch.object(self, "fake_python_stage", warned), \
             mock.patch.object(recap.sys, "stderr", errors):
            with mock.patch.object(recap, "python_stage", warned), \
                 mock.patch.object(recap, "diarize", self.fake_diarize), \
                 mock.patch.object(recap.pins, "check_weights", self.fake_check_weights), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(recap.main(["run", str(self.audio), str(self.out)]), 0)
        self.assertIn(f"warning: {warning}", errors.getvalue())
        self.assertEqual(self.stages()["asr"]["language_warning"], warning)
        self.assertEqual(self.stages()["summary"]["status"], "completed")

        quiet = self.root / "quiet"
        errors = io.StringIO()
        with mock.patch.object(recap.sys, "stderr", errors):
            with mock.patch.object(recap, "python_stage", plain), \
                 mock.patch.object(recap, "diarize", self.fake_diarize), \
                 mock.patch.object(recap.pins, "check_weights", self.fake_check_weights), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(recap.main(["run", str(self.audio), str(quiet)]), 0)
        self.assertNotIn("warning:", errors.getvalue())
        self.assertNotIn("language_warning", json.loads((quiet / "stages.json").read_text())["asr"])

    def test_an_existing_output_folder_is_refused(self):
        self.out.mkdir()
        (self.out / "keep.txt").write_text("mine")
        self.assertEqual(self.main("run", str(self.audio), str(self.out)), 1)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["keep.txt"])

    def test_output_inside_the_checkout_is_refused(self):
        self.assertEqual(self.main("run", str(self.audio), str(ROOT / "out-test")), 1)
        self.assertFalse((ROOT / "out-test").exists())

    def test_a_failed_stage_keeps_earlier_outputs_and_resumes(self):
        self.failing = {"diarize"}
        self.assertEqual(self.main("run", str(self.audio), str(self.out)), 1)
        stages = self.stages()
        self.assertEqual(stages["diarize"]["status"], "failed")
        self.assertIn("Sortformer wrote no output", stages["diarize"]["error"])
        self.assertTrue((self.out / "asr.json").exists())
        asr_digest = stages["asr"]["outputs"]["asr.json"]

        self.failing = set()
        with mock.patch.object(recap, "convert", side_effect=AssertionError("convert reran")), \
             mock.patch.object(recap, "asr", side_effect=AssertionError("asr reran")):
            self.assertEqual(self.main("run", str(self.audio), str(self.out), "--resume"), 0)
        self.assertEqual(self.stages()["asr"]["outputs"]["asr.json"], asr_digest)
        self.assertEqual(self.stages()["summary"]["status"], "completed")

    def test_a_failed_summary_keeps_the_transcript(self):
        self.failing = {"summary"}
        self.assertEqual(self.main("run", str(self.audio), str(self.out)), 1)
        self.assertTrue((self.out / "transcript.md").exists())
        self.assertFalse((self.out / "summary.md").exists())
        self.assertEqual(self.stages()["summary"]["status"], "failed")

    def test_the_summary_stage_runs_the_pinned_recap_and_saves_an_unreadable_reply(self):
        import summary_stage

        class Model:
            replies = []

            def __init__(self, name):
                self.name, self.prompts = name, []
                Model.instance = self

            def render(self, prompt, thinking=False):
                return ("T|" if thinking else "N|") + prompt

            def count(self, text):
                return len(text)

            def generate(self, text, max_tokens, stop=None, budget=None, sampling=None):
                self.prompts.append((text, max_tokens, sampling))
                return Model.replies.pop(0), 10, False

            def reset_peak(self):
                pass

            def peak_bytes(self):
                return 3

        self.out.mkdir()
        lines, partial = self.out / "lines.json", self.out / "partial.json"
        lines.write_text(json.dumps(["[00:00:00] A: hello", "[00:00:04] B: 好"]))
        Model.replies = ['{"decisions": [{"text": "x", "evidence": ["L2", "L9"]}]}']
        summary_stage.main(lines, partial, model_class=Model)
        saved = json.loads(partial.read_text())
        self.assertEqual((Model.instance.name, saved["setting"], saved["fix"]),
                         (recap.pins.RECAP_MODEL, recap.pins.RECAP_SETTING, recap.pins.RECAP_FIX))
        self.assertTrue(Model.instance.prompts[0][0].startswith("T|"))  # sampled thinks
        self.assertIn("L1 [00:00:00] A: hello", Model.instance.prompts[0][0])  # line-ids
        self.assertEqual(saved["notes"]["decisions"], [{"text": "x", "evidence": ["00:00:04"]}])
        self.assertEqual(saved["evidence"], {"evidence_dropped": 1, "items_without_evidence": 0})

        Model.replies = ["no notes here"] * 2  # the two lines, then the first half after split-retry
        with self.assertRaisesRegex(ValueError, "no readable item"):
            summary_stage.main(lines, partial, model_class=Model)
        saved = json.loads(partial.read_text())
        self.assertEqual((saved["status"], saved["notes"]), ("failed", None))
        self.assertEqual([r["reply"] for r in saved["replies"]], ["no notes here"] * 2)

    def test_record_mixes_both_tracks_and_runs_the_pipeline(self):
        recording = self.root.resolve() / "recording"

        def recorder(argv, preexec_fn=None):
            self.assertEqual(argv[:4], ["swift", str(recap.RECORDER), "--out", str(recording)])
            self.assertEqual(argv[4:], ["--app", "Teams", "--mic", "MacBook"])
            recording.mkdir()
            for name, source in (("system.m4a", "sine=f=440:d=2"), ("mic.m4a", "sine=f=880:d=2")):
                layout = ["-ac", "2"] if name == "system.m4a" else []
                subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", source, *layout,
                                "-ar", "48000", "-c:a", "alac", str(recording / name)], check=True)
            return subprocess.CompletedProcess(argv, 0)

        real_run = subprocess.run
        with mock.patch.object(recap.subprocess, "run",
                               side_effect=lambda argv, **k: recorder(argv, **k) if argv[1:2] == [str(recap.RECORDER)]
                               else real_run(argv, **k)):
            self.assertEqual(self.main("record", str(recording), str(self.out), "--app", "Teams", "--mic", "MacBook"),
                             0)
        info = real_run(["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate,channels", "-of", "csv=p=0",
                         str(recording / "mixed.wav")], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(info, "16000,1")
        self.assertEqual(json.loads((self.out / "run.json").read_text())["input_name"], "mixed.wav")
        self.assertTrue((self.out / "summary.md").exists())
        peaks = self.stages()["peaks"]
        self.assertEqual(peaks["stages"]["summary"], 2)
        self.assertTrue(peaks["within_limit"])

    def test_record_refuses_a_used_output_folder_before_recording(self):
        self.out.mkdir()
        (self.out / "keep.txt").write_text("mine")
        with mock.patch.object(recap.subprocess, "run", side_effect=AssertionError("recorded")):
            self.assertEqual(self.main("record", str(self.root / "recording"), str(self.out)), 1)

    def test_a_stage_over_the_memory_limit_is_marked(self):
        check = recap.peaks({"asr": {"peak_bytes": 4_410_000_000}, "summary": {"peak_bytes": 5_100_000_000},
                             "attach": {}})
        self.assertEqual((check["highest_stage"], check["within_limit"]), ("summary", False))
        self.assertEqual(recap.peak_bytes({"peak_footprint_bytes": 2, "mlx_peak_bytes": 7}), 7)

    def test_a_stage_recorded_without_peak_bytes_still_counts(self):
        check = recap.peaks({"asr": {"mlx_peak_bytes": 6_600_000_000}, "summary": {"peak_bytes": 3_600_000_000}})
        self.assertEqual((check["highest_stage"], check["within_limit"]), ("asr", False))

    def test_summarize_updates_the_memory_check(self):
        self.assertEqual(self.main("run", str(self.audio), str(self.out), "--no-summary"), 0)
        self.assertNotIn("summary", self.stages()["peaks"]["stages"])
        self.assertEqual(self.main("summarize", str(self.out)), 0)
        self.assertEqual(self.stages()["peaks"]["stages"]["summary"], 2)

    def test_record_refuses_an_output_folder_inside_the_recording(self):
        with mock.patch.object(recap.subprocess, "run", side_effect=AssertionError("recorded")):
            self.assertEqual(self.main("record", str(self.root / "recording"), str(self.root / "recording" / "out")),
                             1)
            self.assertEqual(self.main("record", str(self.out), str(self.out)), 1)

    def test_who_is_the_default_diarizer(self):
        self.assertEqual(self.main("run", str(self.audio), str(self.out), "--no-summary"), 0)
        self.assertTrue((self.out / "who.raw.json").exists())
        saved = json.loads((self.out / "run.json").read_text())
        self.assertEqual(saved["diarizer"], "who")
        self.assertEqual(saved["models"]["diarization_weights_sha256"], "who-digest")

    def test_sortformer_writes_its_own_raw_output_and_resume_keeps_the_diarizer(self):
        self.failing = {"summary"}
        self.assertEqual(self.main("run", str(self.audio), str(self.out), "--diarizer", "sortformer"), 1)
        self.assertTrue((self.out / "sortformer.raw.json").exists())
        self.assertEqual(json.loads((self.out / "run.json").read_text())["diarizer"], "sortformer")
        self.failing = set()
        self.assertEqual(self.main("run", str(self.audio), str(self.out), "--resume"), 1)
        self.assertEqual(self.main("run", str(self.audio), str(self.out), "--resume", "--diarizer", "sortformer"), 0)

    def test_a_folder_that_records_no_diarizer_resumes_as_sortformer(self):
        # Runs from before the diarizer was recorded used Sortformer, the default then.
        self.failing = {"summary"}
        self.assertEqual(self.main("run", str(self.audio), str(self.out), "--diarizer", "sortformer"), 1)
        manifest = json.loads((self.out / "run.json").read_text())
        del manifest["diarizer"]
        (self.out / "run.json").write_text(json.dumps(manifest))
        self.failing = set()
        self.assertEqual(self.main("run", str(self.audio), str(self.out), "--resume"), 1)
        self.assertEqual(self.main("run", str(self.audio), str(self.out), "--resume", "--diarizer", "sortformer"), 0)

    def test_line_format_survives_render_and_cannot_change_on_resume(self):
        args = ("run", str(self.audio), str(self.out), "--no-summary")
        self.assertEqual(self.main(*args, "--keep-asr-segments"), 0)
        turns = json.loads((self.out / "turns.json").read_text())
        self.assertTrue(turns and all("asr_segment" in turn for turn in turns))
        expected = (self.out / "transcript.md").read_text()
        self.assertEqual(self.main("render", str(self.out)), 0)
        self.assertEqual((self.out / "transcript.md").read_text(), expected)
        self.assertEqual(self.main(*args, "--resume"), 1)
        self.assertEqual(self.main(*args, "--resume", "--keep-asr-segments"), 0)

    def test_english_run_passes_language_and_refuses_mixed_resume(self):
        args = ("run", str(self.audio), str(self.out), "--no-summary")
        self.assertEqual(self.main(*args, "--language", "en"), 0)
        for filename in ("asr.json", "run.json"):
            self.assertEqual(json.loads((self.out / filename).read_text())["language"], "en")
        self.assertEqual(self.main(*args, "--resume"), 1)
        self.assertEqual(self.main(*args, "--language", "en", "--resume"), 0)

    def test_fast_english_call_records_the_model_and_refuses_mixed_resume(self):
        args = ("run", str(self.audio), str(self.out), "--diarizer", "who", "--language", "en", "--no-summary")
        self.assertEqual(self.main(*args), 0)  # Turbo Q4 is the default (decision 28)
        saved = json.loads((self.out / "run.json").read_text())
        self.assertEqual(saved["models"]["asr"], "@".join(recap.pins.ASR_MODELS["turbo-q4"]))
        self.assertEqual(json.loads((self.out / "asr.json").read_text())["variant"], "turbo-q4")
        self.assertEqual(self.main(*args, "--resume", "--asr", "large-v3"), 1)
        self.assertEqual(self.main(*args, "--resume"), 0)

    def test_all_zero_input_skips_both_language_models_but_quiet_signal_does_not(self):
        import asr_stage
        import numpy as np
        from scipy.io import wavfile

        silent = self.root / "silent.wav"
        samples = np.zeros(70000, dtype="float32")
        wavfile.write(silent, 16000, samples)
        self.out.mkdir()
        with mock.patch.object(asr_stage, "snapshot", side_effect=AssertionError("loaded Whisper")):
            asr_stage.main(silent, self.out / "asr.json")
        self.assertEqual(json.loads((self.out / "asr.json").read_text())["segments"], [])
        (self.out / "turns.json").write_text("[]")
        (self.out / "speakers.json").write_text('{"labels": {}}')
        with mock.patch.object(recap, "python_stage", side_effect=AssertionError("loaded recap model")):
            self.assertEqual(recap.summary(self.out)["skipped"], "digital_silence")
        self.assertIn("digitally silent", (self.out / "summary.md").read_text())
        samples[-1] = 1e-12
        wavfile.write(silent, 16000, samples)
        self.assertFalse(asr_stage.digital_silence(samples))

    def test_spectrogram_in_blocks_matches_the_library_bit_for_bit(self):
        import asr_stage
        import numpy as np
        from mlx_whisper.audio import N_SAMPLES, log_mel_spectrogram
        from scipy.io import wavfile

        wav = self.root / "noise.wav"
        rng = np.random.default_rng(3)
        for length in (999, 16000 * 61 + 77):
            wavfile.write(wav, 16000, (rng.standard_normal(length) * 0.1).astype("float32"))
            library = np.array(log_mel_spectrogram(str(wav), 128, padding=N_SAMPLES))
            for frames in (512, 4096, asr_stage.MEL_BLOCK_FRAMES):
                with self.subTest(length=length, block_frames=frames):
                    blocks = np.array(asr_stage.log_mel_blocks(wav, 128, N_SAMPLES, block_frames=frames))
                    self.assertTrue(np.array_equal(library, blocks))

    def test_split_pause_preserves_word_times_and_quiet_nonzero_samples(self):
        import asr_stage
        import numpy as np
        from scipy.io import wavfile

        wav = self.root / "pause.wav"
        samples = np.zeros(7 * 16000 + 17, dtype="float32")
        samples[0] = samples[-1] = 1e-12
        wavfile.write(wav, 16000, samples)
        reply = {"text":" x","segments":[{"start":0.1,"end":0.2,"text":" x",
                                          "words":[{"start":0.1,"end":0.2,"word":" x"}]}]}
        model = mock.MagicMock()
        model.transcribe.return_value = reply
        with mock.patch.dict(sys.modules, {"mlx_whisper":model}), mock.patch.object(asr_stage, "snapshot"), \
             mock.patch.object(asr_stage, "mlx_peak_bytes", return_value=1), \
             mock.patch.object(asr_stage, "limit_mlx_cache", return_value=5):
            target = self.root / "asr.json"
            asr_stage.main(wav, target, "en", pause_mode="split")
        data = json.loads(target.read_text())
        self.assertEqual(model.transcribe.call_count, 2)
        self.assertEqual(data["mlx_cache_limit_bytes"], 5)
        self.assertEqual(data["spans_samples"], [[0,4001],[len(samples)-4001,len(samples)]])
        offset = (len(samples) - 4001) / 16000
        self.assertAlmostEqual(data["segments"][1]["words"][0]["start"], offset + 0.1)
        self.assertAlmostEqual(data["segments"][1]["end"], offset + 0.2)

        args = ("run", str(self.audio), str(self.out), "--no-summary", "--asr", "large-v3")
        turbo = ("run", str(self.audio), str(self.root / "turbo-out"), "--no-summary")
        self.assertEqual(self.main(*turbo, "--asr", "turbo-q4", "--split-digital-pauses"), 1)
        self.assertIn("Turbo invents a different fragment", recap.TURBO_SPLIT_REFUSAL)
        self.assertFalse((self.root / "turbo-out").exists())
        from types import SimpleNamespace

        qwen = SimpleNamespace(out=str(self.root / "qwen-out"), split_digital_pauses=True, asr="qwen3-asr-0.6b")
        with self.assertRaises(ValueError) as refused:
            recap.run(qwen)
        self.assertIn("not qwen3-asr-0.6b", str(refused.exception))
        self.assertNotIn("Turbo", str(refused.exception))
        self.assertFalse((self.root / "qwen-out").exists())
        with self.assertRaisesRegex(ValueError, "full Whisper only"):
            asr_stage.main(wav, self.root / "turbo.json", "zh", "turbo-q4", pause_mode="split")
        self.assertEqual(self.main(*args, "--split-digital-pauses"), 0)
        self.assertEqual(self.main(*args, "--resume"), 1)

    def test_language_check_windows_stay_inside_speech(self):
        import asr_stage

        rate, window = 16000, 30 * 16000
        self.assertEqual(asr_stage.check_windows([], rate), [])
        self.assertEqual(asr_stage.check_windows([(0, 10 * rate)], rate), [(0, 10 * rate)])
        one = asr_stage.check_windows([(0, 600 * rate)], rate)
        self.assertEqual(len(one), 5)
        self.assertTrue(all(b - a == window for a, b in one))
        self.assertEqual([a for a, _ in one], sorted({a for a, _ in one}))
        spans = [(0, 40 * rate), (200 * rate, 260 * rate), (500 * rate, 505 * rate)]
        windows = asr_stage.check_windows(spans, rate)
        self.assertEqual(len(windows), 3)  # 105 s of speech holds three windows
        for a, b in windows:
            self.assertTrue(any(x <= a and b <= y for x, y in spans), (a, b))

    def test_language_check_warns_only_when_most_windows_name_the_other_language(self):
        import asr_stage

        def windows(*found):
            return [{"detected": code} for code in found]

        mixed = asr_stage.verdict(windows("zh", "en", "zh", "zh", "en"), "zh")
        self.assertEqual((mixed["detected"], mixed["warning"]), ("zh", None))
        wrong = asr_stage.verdict(windows("en", "en", "zh", "en", "en"), "zh")
        self.assertEqual(wrong["detected"], "en")
        self.assertIn("sounds like English (4 of 5 windows)", wrong["warning"])
        self.assertIn("--language en", wrong["warning"])
        self.assertIn("rerun with --language zh", asr_stage.verdict(windows("zh"), "en")["warning"])
        tie = asr_stage.verdict(windows("en", "zh"), "zh")
        self.assertEqual((tie["detected"], tie["warning"]), (None, None))
        other = asr_stage.verdict(windows(None, None, "en"), "zh")  # Qwen naming a third language counts for neither
        self.assertEqual(other["detected"], "en")
        self.assertIsNone(asr_stage.verdict([], "zh")["warning"])

    def test_language_check_failure_keeps_the_transcript(self):
        import asr_stage
        import numpy as np
        from scipy.io import wavfile

        wav = self.root / "speech.wav"
        wavfile.write(wav, 16000, np.full(16000, 0.01, dtype="float32"))
        reply = {"text": " x", "segments": [{"start": 0.1, "end": 0.2, "text": " x",
                                             "words": [{"start": 0.1, "end": 0.2, "word": " x"}]}]}
        model = mock.MagicMock()
        model.transcribe.return_value = reply
        targets = {}
        for name, failing in (("checked", False), ("failed", True)):
            found = [{"detected": "en", "start_samples": 0, "end_samples": 16000}]
            side = RuntimeError("no model") if failing else None
            with mock.patch.dict(sys.modules, {"mlx_whisper": model}), mock.patch.object(asr_stage, "snapshot"), \
                 mock.patch.object(asr_stage, "whisper_languages", return_value=found, side_effect=side), \
                 mock.patch.object(asr_stage, "mlx_peak_bytes", return_value=1), \
                 mock.patch.object(asr_stage, "limit_mlx_cache", return_value=5):
                targets[name] = self.root / f"{name}.json"
                asr_stage.main(wav, targets[name], "zh")
        checked, failed = (json.loads(targets[n].read_text()) for n in ("checked", "failed"))
        self.assertIn("sounds like English", checked["language_check"]["warning"])
        self.assertEqual(failed["language_check"]["error"], "RuntimeError: no model")
        self.assertIsNone(failed["language_check"]["warning"])
        self.assertEqual((checked["text"], checked["segments"]), (failed["text"], failed["segments"]))
        self.assertEqual(model.transcribe.call_count, 2)

    def test_language_check_evaluation_scores_both_settings_and_skips_silence(self):
        import asr_stage
        import language_check_eval
        import numpy as np
        from scipy.io import wavfile

        fixtures = self.root / "fixtures"
        for name, language, samples in (("english", "en", np.full(16000, 100, np.int16)),
                                        ("mandarin", None, np.full(16000, 100, np.int16)),
                                        ("silence", None, np.zeros(16000, np.int16))):
            (fixtures / name).mkdir(parents=True)
            wavfile.write(fixtures / name / "call.wav", 16000, samples)
            (fixtures / name / "manifest.json").write_text(json.dumps({"language": language} if language else {}))

        def check(samples, rate, language, model, path):  # hears English everywhere
            return asr_stage.verdict([{"detected": "en"}], language)

        with mock.patch.object(language_check_eval, "model_path", return_value="model"):
            rows = language_check_eval.evaluate(fixtures, "large-v3", check)
        self.assertEqual(rows["silence"], {"spoken": "zh", "skipped": "digital_silence"})
        self.assertEqual((rows["english"]["warns_when_right"], rows["english"]["warns_when_wrong"]), (False, True))
        self.assertEqual((rows["mandarin"]["warns_when_right"], rows["mandarin"]["warns_when_wrong"]), (True, False))
        self.assertEqual(language_check_eval.summary(rows),
                         {"recordings": 3, "checked": 2, "false_warnings": ["mandarin"],
                          "missed_wrong_language": ["mandarin"], "errors": []})

    def test_qwen_writes_whisper_shaped_asr_with_the_language_declared(self):
        import asr_stage
        import numpy as np
        from scipy.io import wavfile
        from types import SimpleNamespace

        wav = self.root / "speech.wav"
        wavfile.write(wav, 16000, np.full(16000, 0.01, dtype="float32"))
        result = SimpleNamespace(text="hi there", language="Chinese", chunks=[
            {"start": 0.0, "end": 0.9, "text": "我们 OK", "language": "Chinese", "finish_reason": "stop",
             "truncated": False, "generated_tokens": 3, "max_new_tokens": 64}],
            segments=[{"text": "OK", "start": 0.5, "end": 0.7}, {"text": "我们", "start": 0.1, "end": 0.4}])
        transcribe = mock.Mock(return_value=result)
        fake = SimpleNamespace(ForcedAligner=mock.Mock(), transcribe=transcribe)
        with mock.patch.dict(sys.modules, {"mlx_qwen3_asr": fake}), \
             mock.patch.object(asr_stage, "snapshot", return_value="model"), \
             mock.patch.object(asr_stage, "mlx_peak_bytes", return_value=1), \
             mock.patch.object(asr_stage, "limit_mlx_cache", return_value=5):
            target = self.root / "asr.json"
            asr_stage.main(wav, target, "zh", "qwen3-asr-0.6b")
        data = json.loads(target.read_text())
        self.assertEqual(transcribe.call_args_list[0].kwargs["language"], "Chinese")
        # then the language check, on the one window of speech, with no language given
        self.assertEqual(transcribe.call_count, 2)
        self.assertNotIn("language", transcribe.call_args_list[1].kwargs)
        self.assertEqual(data["language_check"]["detected"], "zh")
        self.assertIsNone(data["language_check"]["warning"])
        self.assertEqual((data["model"], data["language"], data["mlx_cache_limit_bytes"]), ("Qwen/Qwen3-ASR-0.6B", "zh", 5))
        self.assertEqual([w["word"] for w in data["segments"][0]["words"]], ["我们", " OK"])
        with self.assertRaises(ValueError):
            asr_stage.main(wav, target, "zh", "qwen3-asr-0.6b", pause_mode="split")

    def test_qwen_run_records_the_aligner_and_resumes_only_with_it(self):
        out = self.root / "qwen-run"
        recap.prepare(self.audio, out, False, asr_model="qwen3-asr-0.6b")
        manifest = json.loads((out / "run.json").read_text())
        self.assertEqual(manifest["models"]["asr_aligner"], "@".join(recap.pins.QWEN_ALIGNER))
        recap.prepare(self.audio, out, True, asr_model="qwen3-asr-0.6b")
        manifest["models"]["asr_aligner"] = "Qwen/Qwen3-ForcedAligner-0.6B@0000000"
        (out / "run.json").write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "forced aligner"):
            recap.prepare(self.audio, out, True, asr_model="qwen3-asr-0.6b")
        recap.prepare(self.audio, self.root / "whisper-run", False)
        self.assertNotIn("asr_aligner", json.loads((self.root / "whisper-run" / "run.json").read_text())["models"])

    def test_qwen_words_get_the_chunk_punctuation_back(self):
        import asr_stage

        def segment(text, *texts, start=0.0):
            return {"start": start, "end": start + 1, "text": text,
                    "words": [{"word": t, "start": start, "end": start} for t in texts]}

        segments = asr_stage.punctuated([
            segment("「我们开会，好的。」", "我们", "开会", "好的"),
            segment(" Hello, OK.", " Hello", " OK", start=1.0),
            segment("嗯。", start=2.0),  # the aligner gave this chunk no words
            segment("  ", start=3.0),
            segment("这样 X 吧。", "这样", "吧")])  # an unplaced word keeps the rest in step
        self.assertEqual([w["word"] for w in segments[0]["words"]], ["「我们", "开会，", "好的。」"])
        self.assertEqual([w["word"] for w in segments[1]["words"]], [" Hello,", " OK."])
        self.assertEqual((segments[2]["words"], segments[2]["aligned"]),
                         ([{"word": "嗯。", "start": 2.0, "end": 3.0}], False))
        self.assertEqual((segments[3]["words"], "aligned" in segments[3]), ([], False))
        self.assertEqual([w["word"] for w in segments[4]["words"]], ["这样", "吧。"])
        turns = pipeline.attach({"segments": segments[:3]}, segs(("S1", 0.0, 9.0)))
        self.assertIn("开会，好的。", "".join(t["text"] for t in turns))

    def test_qwen_punctuation_survives_chunk_edges_and_case(self):
        import asr_stage
        from types import SimpleNamespace

        def chunk(start, text):
            return {"start": start, "end": start + 2, "text": text, "language": "Chinese", "finish_reason": "stop",
                    "truncated": False, "generated_tokens": 1, "max_new_tokens": 9}

        # 好的 is timed just before its chunk starts, so qwen_report puts it in the chunk before.
        result = SimpleNamespace(text="", language="Chinese", chunks=[chunk(0.0, "我们开会。"), chunk(2.0, "好的，走吧。")],
                                 segments=[{"text": "我们", "start": 0.1, "end": 0.5},
                                           {"text": "开会", "start": 0.6, "end": 1.5},
                                           {"text": "好的", "start": 1.95, "end": 2.3},
                                           {"text": "走吧", "start": 2.5, "end": 3.0}])
        segments = asr_stage.punctuated(asr_stage.qwen_report(result, "zh")["segments"])
        self.assertEqual([[w["word"] for w in s["words"]] for s in segments], [["我们", "开会。", "好的，"], ["走吧。"]])

        def segment(text, *texts):
            return {"start": 0.0, "end": 1.0, "text": text, "words": [{"word": t, "start": 0, "end": 0} for t in texts]}

        # The aligner's case and width can differ from the chunk's; an unmatched word leaves the others in place.
        segments = asr_stage.punctuated([segment("Hello, ok. Ｆine!", " hello", " OK", " fine"),
                                         segment("三点，开会。", "3", "点", "开会")])
        self.assertEqual([w["word"] for w in segments[0]["words"]], [" hello,", " OK.", " fine!"])
        self.assertEqual([w["word"] for w in segments[1]["words"]], ["3", "点，", "开会。"])

    def test_qwen_punctuation_inside_words_and_spacing(self):
        import asr_stage

        def words(*segments):
            placed = asr_stage.punctuated([{"start": float(i), "end": i + 1.0, "text": text,
                                            "words": [{"word": t, "start": 0, "end": 0} for t in texts]}
                                           for i, (text, *texts) in enumerate(segments)])
            return [[w["word"] for w in s["words"]] for s in placed]

        # A mark inside a word stays in it, whether the aligner dropped it or split the word there.
        self.assertEqual(words(("I don't know.", " I", " dont", " know")), [[" I", " don't", " know."]])
        self.assertEqual(words(("I don't know.", " I", " don", " t", " know")), [[" I", " don'", "t", " know."]])
        self.assertEqual(words(("版本 3.5 好的。", "版本", " 3", " 5", "好的")), [["版本", " 3.", "5", "好的。"]])
        self.assertEqual(words(("an e-mail, ok", " an", " e", " mail", " ok")), [[" an", " e-", "mail,", " ok"]])
        # A Latin word that doesn't start with an ASCII letter still gets its space; a wide word never does.
        self.assertEqual(words(("thanks Émile.", " thanks", "Émile")), [[" thanks", " Émile."]])
        self.assertEqual(words(("我们 OK 吧", "我们", " OK", "吧"), ("Next", "Next")), [["我们", " OK", "吧"], [" Next"]])
        # A word missing from its chunk doesn't jump into the next while its own chunk still has text.
        self.assertEqual(words(("我们去，", "我们", "吧"), ("走吧。好", "走", "吧", "好")),
                         [["我们", "吧，"], ["走", "吧。", "好"]])
        # A word the aligner misspelled takes the marks after the text it stands for, not the word before it.
        self.assertEqual(words(("A b, c.", " A", " x", " c")), [[" A", " x,", " c."]])
        self.assertEqual(words(("A b.", " A", " x")), [[" A", " x."]])
        self.assertEqual(words(("「b」 c.", "x", " c")), [["「x」", " c."]])
        # An unaligned chunk keeps only the text the words before it didn't take, and a mark-only word is dropped.
        self.assertEqual(words(("好。", "好", "的"), ("的走吧。",)), [["好。", "的"], ["走吧。"]])
        self.assertEqual(words(("好，走。", "好", "，", "走")), [["好，", "走。"]])

    def test_qwen_text_without_chunks_still_gives_words(self):
        import asr_stage
        from types import SimpleNamespace

        aligned = SimpleNamespace(text="好的，走吧。", language="Chinese", chunks=None,
                                  segments=[{"text": "走吧", "start": 1.0, "end": 1.5},
                                            {"text": "好的", "start": 0.1, "end": 0.5}])
        self.assertEqual(asr_stage.qwen_report(aligned, "zh")["segments"], [])
        segments = asr_stage.punctuated([asr_stage.whole_chunk(aligned, 2.0)])
        self.assertEqual([w["word"] for w in segments[0]["words"]], ["好的，", "走吧。"])
        segments = asr_stage.punctuated([asr_stage.whole_chunk(SimpleNamespace(text="嗯。", language="Chinese",
                                                                               segments=[]), 2.0)])
        self.assertEqual((segments[0]["words"], segments[0]["aligned"]), ([{"word": "嗯。", "start": 0.0, "end": 2.0}],
                                                                          False))

    def test_qwen_copies_match_experiments_qwen3_asr(self):
        import importlib.util
        import asr_stage
        from types import SimpleNamespace

        spec = importlib.util.spec_from_file_location("qwen3_asr_for_pipeline", ROOT / "experiments/qwen3-asr/run.py")
        original = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(original)
        result = SimpleNamespace(text="t", language="English", chunks=[
            {"start": 0.0, "end": 2.0, "text": " a b", "language": "English", "finish_reason": "stop",
             "truncated": False, "generated_tokens": 2, "max_new_tokens": 9},
            {"start": 2.0, "end": 3.0, "text": " c", "language": "English", "finish_reason": "length",
             "truncated": True, "generated_tokens": 9, "max_new_tokens": 9}],
            segments=[{"text": "c", "start": 2.1, "end": 2.5}, {"text": "a", "start": 0.0, "end": 0.5},
                      {"text": "，", "start": 0.6, "end": 0.6}, {"text": "b", "start": 1.0, "end": 1.5}])
        expected = original.report(result, "declared", "en")
        del expected["settings"]
        self.assertEqual(asr_stage.qwen_report(result, "en"), expected)
        self.assertEqual(asr_stage.QWEN_LANGUAGES, original.LANGUAGES)
        self.assertEqual(asr_stage.QWEN_SETTINGS, original.SETTINGS)
        self.assertEqual(asr_stage.ASR_MODELS["qwen3-asr-0.6b"],
                         (original.MODELS["0.6b"]["repository"], original.MODELS["0.6b"]["revision"]))
        self.assertEqual(asr_stage.QWEN_ALIGNER, (original.ALIGNER["repository"], original.ALIGNER["revision"]))
        self.assertEqual(asr_stage.QWEN_PATTERNS, original.PATTERNS)

    def test_resume_refuses_a_different_recording(self):
        self.failing = {"asr"}
        self.main("run", str(self.audio), str(self.out))
        other = self.root / "other.wav"
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=220:d=2",
                        str(other)], check=True)
        self.assertEqual(self.main("run", str(other), str(self.out), "--resume"), 1)

    def test_renaming_and_merging_rerender_without_inference(self):
        self.main("run", str(self.audio), str(self.out))
        (self.out / "speakers.json").write_text(json.dumps({"labels": {"Speaker_0": "Host", "Speaker_1": "Host"}}))
        with mock.patch.object(recap, "python_stage", side_effect=AssertionError("inference reran")), \
             contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(recap.main(["render", str(self.out)]), 0)
        self.assertIn("summarize --replace", printed.getvalue())
        text = (self.out / "transcript.md").read_text()
        self.assertIn("**[00:00:00] Host:** 我們週五 demo好的", text)
        self.assertNotIn("Speaker A", text)

    def test_run_json_records_the_weights_and_environment(self):
        self.assertEqual(self.main("run", str(self.audio), str(self.out), "--no-summary"), 0)
        manifest = json.loads((self.out / "run.json").read_text())
        self.assertEqual(manifest["models"]["diarization_weights_sha256"], "who-digest")
        for key in ("macos", "mac_model", "chip", "memory_gb", "python", "mlx", "swift", "ffmpeg"):
            self.assertIn(key, manifest["environment"])

    def test_changed_weights_are_refused_before_any_stage(self):
        self.failing = {"weights"}
        self.assertEqual(self.main("run", str(self.audio), str(self.out)), 1)
        self.assertFalse(self.out.exists())

    def test_resume_after_diarize_skips_the_weights_check(self):
        self.failing = {"summary"}
        self.main("run", str(self.audio), str(self.out))
        self.failing = {"weights"}
        self.assertEqual(self.main("run", str(self.audio), str(self.out), "--resume"), 0)

    def test_summarize_refuses_to_replace_without_asking(self):
        self.main("run", str(self.audio), str(self.out))
        before = (self.out / "summary.md").read_text()
        self.assertEqual(self.main("summarize", str(self.out)), 1)
        self.assertEqual((self.out / "summary.md").read_text(), before)
        self.assertEqual(self.stages()["summary"]["status"], "completed")
        self.assertEqual(self.main("summarize", str(self.out), "--replace"), 0)


class Pins(unittest.TestCase):
    def test_swift_revisions_come_from_package_resolved_and_match_package_swift(self):
        manifest = (ROOT / "experiments/pipelines/whisper-sortformer/Package.swift").read_text()
        for revision in (recap.pins.FLUIDAUDIO_REVISION, recap.pins.WHO_SDK_REVISION):
            self.assertRegex(revision, r"^[0-9a-f]{40}$")
            self.assertIn(f'revision: "{revision}"', manifest)

    def test_weights_are_checked_by_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "coreml-int8"
            (folder / "model.mlmodelc").mkdir(parents=True)
            (folder / "model.mlmodelc" / "weight.bin").write_bytes(b"weights")
            digest = recap.pins.tree_sha256(folder)
            with mock.patch.object(recap.pins, "diarizer_weights", return_value=(folder, digest)):
                self.assertEqual(recap.pins.check_weights("who"), digest)
                (folder / "model.mlmodelc" / "weight.bin").write_bytes(b"updated")
                with self.assertRaisesRegex(ValueError, "not the pinned"):
                    recap.pins.check_weights("who")
            with mock.patch.object(recap.pins, "diarizer_weights", return_value=(Path(directory) / "none", digest)):
                with self.assertRaisesRegex(ValueError, "run `recap.py setup` first"):
                    recap.pins.check_weights("who")


class KeepPinnedModels(unittest.TestCase):
    """#138: pinned snapshots get a ref, so `hf cache prune` keeps them; checked on a fake cache, never the real one."""
    UNPINNED = "0123456789abcdef0123456789abcdef01234567"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.cache = self.home / "hub"

    def cached(self, repo, revision):
        """A snapshot laid out as huggingface_hub downloads it by commit hash: a blob, a symlink to it, no refs."""
        folder = self.cache / f"models--{repo.replace('/', '--')}"
        (folder / "blobs").mkdir(parents=True)
        (folder / "blobs" / "f00d").write_text("{}")
        snapshot = folder / "snapshots" / revision
        snapshot.mkdir(parents=True)
        (snapshot / "config.json").symlink_to("../../blobs/f00d")
        return snapshot

    def hf(self, *arguments):
        """The hf CLI of this uv project's huggingface_hub, on the fake cache only."""
        executable = Path(sys.executable).with_name("hf")
        if not executable.exists():
            self.skipTest("the hf CLI is not installed beside this Python")
        env = {**os.environ, "HF_HOME": str(self.home), "HF_HUB_OFFLINE": "1", "NO_COLOR": "1"}
        return subprocess.run([str(executable), "cache", *arguments, "--cache-dir", str(self.cache)], env=env,
                              capture_output=True, text=True, check=True).stdout

    def refs(self):
        from huggingface_hub import scan_cache_dir

        return {(repo.repo_id, revision.commit_hash): set(revision.refs)
                for repo in scan_cache_dir(self.cache).repos for revision in repo.revisions}

    def test_a_pinned_download_gets_a_ref_and_prune_keeps_it(self):
        repo, revision = pins.SUMMARY_REPO, pins.SUMMARY_REVISION
        snapshot = self.cached(repo, revision)
        self.cached("example/unpinned", self.UNPINNED)
        with mock.patch("huggingface_hub.snapshot_download", return_value=str(snapshot)) as download:
            self.assertEqual(pins.snapshot(repo, revision), str(snapshot))
        download.assert_called_once_with(repo_id=repo, revision=revision, allow_patterns=None)
        ref = f"meeting-recap-{revision[:12]}"
        self.assertEqual((snapshot.parent.parent / "refs" / ref).read_text(), revision)
        self.assertEqual(self.refs(), {(repo, revision): {ref}, ("example/unpinned", self.UNPINNED): set()})
        listed = {row["repo_id"]: row["refs"] for row in json.loads(self.hf("ls", "--format", "json"))}
        self.assertEqual(listed, {repo: [ref], "example/unpinned": []})
        pruned = self.hf("prune", "--dry-run")
        self.assertIn("example/unpinned", pruned)
        self.assertNotIn(repo, pruned)
        self.assertTrue(snapshot.is_dir())

    def test_keeping_twice_changes_nothing_and_two_revisions_of_one_repo_both_keep(self):
        first = self.cached("example/two", "1" * 40)
        second = first.parent / ("2" * 40)
        shutil.copytree(first, second, symlinks=True)
        ref = pins.keep(first)
        written = ref.stat().st_mtime_ns
        self.assertEqual(pins.keep(first), ref)
        self.assertEqual(ref.stat().st_mtime_ns, written)
        pins.keep(second)
        self.assertEqual(sorted(p.name for p in ref.parent.iterdir()),
                         ["meeting-recap-111111111111", "meeting-recap-222222222222"])
        self.assertEqual(self.refs()[("example/two", "2" * 40)], {"meeting-recap-222222222222"})

    def test_a_cache_without_write_access_warns_and_still_returns_the_snapshot(self):
        repo, revision = pins.SUMMARY_REPO, pins.SUMMARY_REVISION
        snapshot = self.cached(repo, revision)
        folder = snapshot.parent.parent
        folder.chmod(0o555)
        self.addCleanup(folder.chmod, 0o755)
        error = io.StringIO()
        with mock.patch("huggingface_hub.snapshot_download", return_value=str(snapshot)), \
                contextlib.redirect_stderr(error):
            self.assertEqual(pins.snapshot(repo, revision), str(snapshot))
        self.assertIn("could not write the meeting-recap-", error.getvalue())
        with self.assertRaises(OSError):
            pins.keep(snapshot)

    def test_keep_leaves_nothing_but_the_ref_in_refs(self):
        ref = pins.keep(self.cached("example/clean", "3" * 40))
        self.assertEqual([p.name for p in ref.parent.iterdir()], [ref.name])
        self.assertEqual([p.name for p in ref.parent.parent.iterdir() if p.name.endswith(".partial")], [])

    def test_keep_refuses_a_path_that_is_not_a_cached_snapshot(self):
        for path in [self.home, self.home / "snapshots" / "main", self.home / "snapshots" / ("1" * 40)]:
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "not a cached Hugging Face snapshot"):
                pins.keep(path)

    def test_keep_models_refs_the_cached_pins_of_every_experiment_without_downloading(self):
        revisions = keep_models.pinned_revisions()
        # Pins from the pipeline and from experiments that call snapshot_download themselves.
        self.assertLessEqual({pins.SUMMARY_REVISION, pins.QWEN_ALIGNER[1], *(r for _, r in pins.ASR_MODELS.values()),
                              *(r for _, r, _ in pins.RECAP_MODELS.values())}, revisions)
        mlx = (ROOT / "experiments/mlx/run.py").read_text()
        self.assertTrue(set(keep_models.HASH_IN_TEXT.findall(mlx)) <= revisions)
        self.assertNotIn(self.UNPINNED, revisions)
        pinned = [self.cached(repo, revision) for repo, revision in [pins.QWEN_ALIGNER, pins.ASR_MODELS["turbo-q4"]]]
        self.cached("example/unpinned", self.UNPINNED)
        output = io.StringIO()
        with mock.patch.dict(sys.modules, {"huggingface_hub": None}), \
                mock.patch.object(sys, "argv", ["keep_models.py", "--cache-dir", str(self.cache)]), \
                contextlib.redirect_stdout(output):
            keep_models.main()
        self.assertIn("2 pinned snapshots", output.getvalue())
        self.assertIn(f"kept {pins.QWEN_ALIGNER[0]}@{pins.QWEN_ALIGNER[1]}", output.getvalue())
        refs = self.refs()
        for snapshot in pinned:
            self.assertEqual(len(refs[next(k for k in refs if k[1] == snapshot.name)]), 1)
        self.assertEqual(refs[("example/unpinned", self.UNPINNED)], set())
        self.assertNotIn(pins.QWEN_ALIGNER[0], self.hf("prune", "--dry-run"))


if __name__ == "__main__":
    unittest.main()
