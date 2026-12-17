"""Exercise the decoding settings comparison's entry point and table without running any model (#55)."""
from pathlib import Path
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[2] / "experiments/synthetic-call"
sys.path.insert(0, str(HERE))
import decoding_settings_table as table  # noqa: E402


def scores(zh, en, calls):
    return {"groups": {"zh": {"errors": zh, "rate": zh / 100}, "en": {"errors": en, "rate": en / 1000}},
            "calls": {name: {"language": language, "errors": errors} for name, language, errors in calls}}


class Table(unittest.TestCase):
    def test_rows_follow_the_settings_and_calls_put_mandarin_first(self):
        text = table.tables({"pipeline": scores(30, 6, [("english-a", "en", 6), ("b", "zh", 30)]),
                             "baseline": scores(28, 5, [("english-a", "en", 5), ("b", "zh", 28)])})
        lines = text.splitlines()
        self.assertEqual(lines[2], "| No word timestamps, temperature zero (component baseline) | 28 (28.00%) | 5 (0.50%) |")
        self.assertTrue(lines[3].startswith("| Word timestamps, temperature fallback"))
        self.assertIn("| Call | Language | baseline | pipeline |", lines)
        self.assertLess(lines.index("| b | zh | 28 | 30 |"), lines.index("| english-a | en | 5 | 6 |"))

    def test_reads_each_settings_scores_from_its_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "word-timestamps"
            folder.mkdir()
            (folder / "scores.json").write_text(json.dumps(scores(1, 2, [("b", "zh", 1)])))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                table.main(tmp)
            self.assertIn("| Word timestamps, temperature zero | 1 (1.00%) | 2 (0.20%) |", output.getvalue())


class EntryPoint(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run([HERE / "decoding_settings_run.sh", *args], capture_output=True, text=True)

    def test_refuses_bad_arguments_before_any_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_script(tmp).returncode, 2)
            refused = self.run_script(tmp, "relative")
            self.assertEqual(refused.returncode, 2)
            self.assertIn("absolute", refused.stderr)
            inside = self.run_script(tmp, str(HERE / "results-inside-git"))
            self.assertEqual(inside.returncode, 2)
            self.assertFalse((HERE / "results-inside-git").exists())


if __name__ == "__main__":
    unittest.main()
