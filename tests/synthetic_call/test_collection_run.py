"""Exercise the comparison's entry point without running any model."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[2] / "experiments/synthetic-call"
sys.path.insert(0, str(HERE))
import collection_weights as weights  # noqa: E402


def run(*args):
    return subprocess.run([HERE / "collection_run.sh", *args], capture_output=True, text=True)


class EntryPoint(unittest.TestCase):
    def test_plan_lists_every_step_without_touching_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "results"
            done = run(tmp, str(target), "--plan")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(done.stdout.split(), ["decode", "recaps", "diarize", "split", "turns", "replays",
                                                   "scores"])
            self.assertFalse(target.exists())

    def test_refuses_unusable_arguments_before_any_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            for args, message in (((tmp,), "usage"), ((tmp, "relative"), "absolute"),
                                  ((tmp + "/none", tmp + "/new"), "no fixtures"), ((tmp, tmp), "already exists"),
                                  ((tmp, tmp + "/new", "--step", "other"), "unknown step"),
                                  ((tmp, tmp + "/new", "--other"), "usage"),
                                  ((tmp, tmp + "/new", "--resume"), "no RESULTS folder to resume"),
                                  ((tmp, tmp, "--resume", "x"), "usage")):
                done = run(*args)
                self.assertEqual(done.returncode, 2, args)
                self.assertIn(message, done.stderr)
                self.assertEqual(done.stdout, "")


class RecapCells(unittest.TestCase):
    """A recap cell that fails is recorded and the step goes on; a finished or recorded cell is kept."""

    def setUp(self):
        import collection_followup
        self.followup = collection_followup
        self.directory = tempfile.TemporaryDirectory()
        self.case = Path(self.directory.name) / "english-audit"
        self.case.mkdir()

    def tearDown(self):
        self.directory.cleanup()

    def cell(self, arm, code):
        script = ("import json, pathlib, sys; f = pathlib.Path(sys.argv[1]); f.mkdir(); "
                  "(f / '.summary.partial.json').write_text('{}'); " + code)
        self.followup.recap(self.case, arm, [sys.executable, "-c", script, self.case / arm])

    def test_a_failed_cell_is_recorded_and_kept(self):
        stages = {"summary": {"status": "failed", "error": "ValueError: summary model returned no JSON object"}}
        self.cell("fast", f"(f / 'stages.json').write_text({json.dumps(json.dumps(stages))}); sys.exit(1)")
        marker = json.loads((self.case / "fast.failed.json").read_text())
        self.assertEqual(marker, {"returncode": 1, "replies": ".summary.partial.json",
                                  "reason": "summary: ValueError: summary model returned no JSON object"})
        self.cell("fast", "raise SystemExit('reran')")  # the recorded failure is not run again
        self.assertTrue((self.case / "fast.time").exists())

    def test_a_failed_extract_reply_is_recorded(self):
        stages = {"summary": {"status": "failed", "error": "StageError: summary_stage.py exited 1"}}
        partial = {"failed": "summary model returned no JSON object"}
        self.cell("fast", f"(f / 'stages.json').write_text({json.dumps(json.dumps(stages))}); "
                          f"(f / '.summary.partial.json').write_text({json.dumps(json.dumps(partial))}); sys.exit(1)")
        marker = json.loads((self.case / "fast.failed.json").read_text())
        self.assertEqual(marker["reason"], "summary: summary model returned no JSON object")

    def test_a_recorded_reason_names_no_absolute_path(self):
        root = self.followup.ROOT
        error = ("StageError: exited with code 1; last lines of logs/summary.log:\n"
                 f'  File "{root}/experiments/pipelines/whisper-sortformer/pipeline.py", line 224, in parse_notes\n'
                 '  File "/Users/someone/elsewhere/site-packages/mlx_lm/generate.py", line 9, in run\n'
                 "  ValueError: summary model returned no JSON object")
        stages = {"summary": {"status": "failed", "error": error}}
        self.cell("fast", f"(f / 'stages.json').write_text({json.dumps(json.dumps(stages))}); sys.exit(1)")
        reason = json.loads((self.case / "fast.failed.json").read_text())["reason"]
        self.assertIn('File "experiments/pipelines/whisper-sortformer/pipeline.py", line 224', reason)
        self.assertIn('File "<outside repo>", line 9', reason)
        self.assertIn("logs/summary.log", reason)  # a relative path is left as it is
        self.assertNotIn(str(Path.home()), reason)
        self.assertNotIn("/Users/", reason)

    def test_a_failure_before_the_recap_model_stops_the_run(self):
        stages = {"asr": {"status": "failed", "error": "OSError: turbo weights not in the cache"}}
        with self.assertRaises(subprocess.CalledProcessError):
            self.cell("fast", f"(f / 'stages.json').write_text({json.dumps(json.dumps(stages))}); sys.exit(1)")
        self.assertFalse((self.case / "fast.failed.json").exists())

    def test_a_summary_crash_that_is_not_a_reply_stops_the_run(self):
        stages = {"summary": {"status": "failed", "error": "StageError: the transcript is empty"}}
        with self.assertRaises(subprocess.CalledProcessError):
            self.cell("fast", f"(f / 'stages.json').write_text({json.dumps(json.dumps(stages))}); sys.exit(1)")
        self.assertFalse((self.case / "fast.failed.json").exists())

    def test_a_finished_cell_is_not_rerun(self):
        self.cell("exact", "(f / 'summary.json').write_text('{}')")
        self.cell("exact", "raise SystemExit('reran')")
        self.assertFalse((self.case / "exact.failed.json").exists())

    def test_a_cell_that_stopped_on_another_failure_is_redone_from_the_start(self):
        stages = {"asr": {"status": "failed", "error": "OSError: turbo weights not in the cache"}}
        with self.assertRaises(subprocess.CalledProcessError):
            self.cell("fast", f"(f / 'stages.json').write_text({json.dumps(json.dumps(stages))}); "
                              "print('first'); sys.exit(1)")
        # The fake cell refuses an existing folder, as recap.py run does, so this passes only if the attempt is gone.
        self.cell("fast", "(f / 'summary.json').write_text('{}'); print('second')")
        self.assertFalse((self.case / "fast" / "stages.json").exists())
        self.assertEqual((self.case / "fast.log").read_text(), "second\n")


class Units(unittest.TestCase):
    """A phase rerun on a folder it stopped in keeps finished units and redoes the rest."""

    def setUp(self):
        import collection_followup
        self.followup = collection_followup
        self.directory = tempfile.TemporaryDirectory()
        self.case = Path(self.directory.name) / "onboarding"
        self.case.mkdir()

    def tearDown(self):
        self.directory.cleanup()

    def test_a_unit_whose_output_exists_is_kept_and_an_unfinished_one_is_redone(self):
        done = self.case / "who.json"
        script = "import sys; print(sys.argv[1])"
        self.followup.timed(self.case, "who", [sys.executable, "-c", script, "first"], done)
        self.followup.timed(self.case, "who", [sys.executable, "-c", script, "second"], done)
        self.assertEqual((self.case / "who.log").read_text(), "second\n")  # no output yet, so redone
        done.write_text("{}")
        self.followup.timed(self.case, "who", [sys.executable, "-c", script, "third"], done)
        self.assertEqual((self.case / "who.log").read_text(), "second\n")

    def test_a_rerun_refuses_a_file_that_differs_from_what_it_computed(self):
        self.followup.keep(self.case / "spans.json", [(0, 16000)])
        self.followup.keep(self.case / "spans.json", [(0, 16000)])
        with self.assertRaises(ValueError):
            self.followup.keep(self.case / "spans.json", [(0, 8000)])

    def test_a_turn_evaluation_is_published_only_when_it_succeeds(self):
        fake = Path(self.directory.name) / "collection_turn_order.py"
        fake.write_text("import pathlib, sys; review = pathlib.Path(sys.argv[3]); review.mkdir(); print('{}'); "
                        "sys.exit(0 if (review.parent / 'ok').exists() else 1)")
        original, self.followup.HERE = self.followup.HERE, fake.parent
        try:
            with self.assertRaises(subprocess.CalledProcessError):
                self.followup.turn_order(self.case, self.case)
            self.assertFalse((self.case / "turn-order.json").exists())
            (self.case / "ok").touch()
            self.followup.turn_order(self.case, self.case)  # the failed attempt's review folder is replaced
            self.assertEqual((self.case / "turn-order.json").read_text(), "{}\n")
            self.followup.turn_order(self.case, self.case)  # and a finished one is kept
        finally:
            self.followup.HERE = original


class Weights(unittest.TestCase):
    def test_digest_matches_the_pipeline_format_and_check_refuses_a_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "ls-eend"
            (folder / "sub").mkdir(parents=True)
            (folder / "sub/a.bin").write_bytes(b"a")
            first = weights.tree_sha256(folder)
            (folder / "sub/a.bin").write_bytes(b"b")
            self.assertNotEqual(first, weights.tree_sha256(folder))
            with self.assertRaises(ValueError):
                weights.check("ls-eend", root)

    def test_pins_match_the_digests_the_runner_requires(self):
        import ast
        tree = ast.parse((HERE / "collection_followup.py").read_text())
        required = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                        and n.targets[0].id == "ALT_DIGESTS")
        self.assertEqual(required, {k: v["tree_sha256"] for k, v in weights.SOURCES.items()})


if __name__ == "__main__":
    unittest.main()
