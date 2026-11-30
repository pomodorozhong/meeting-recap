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
