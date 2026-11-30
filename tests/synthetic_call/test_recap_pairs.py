"""The recap pairs' sheets and report when a recap failed, without running any model."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "experiments/synthetic-call"))
import collection_recap_pairs as pairs  # noqa: E402


class FailedRecap(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / "batch.json").write_text(json.dumps({"settings": pairs.SETTINGS}))
        for call in pairs.CHECKS:
            for name in pairs.SETTINGS:
                folder = self.root / call / name
                folder.mkdir(parents=True)
                if (call, name) == ("english-audit", "turbo-sortformer"):
                    (self.root / call / f"{name}.failed.json").write_text(json.dumps({"reason": "summary: no JSON"}))
                    continue
                (folder / "summary.md").write_text(f"# {name}\n- fact (00:00:01)\n")
                (folder / "transcript.md").write_text("**[00:00:01] Speaker A:** hello\n")
                (folder / "summary.json").write_text(json.dumps({"checks": {"evidence_dropped": 0,
                                                                            "items_without_evidence": 0}}))
                (folder / "turns.json").write_text("[]")
                (folder / "stages.json").write_text(json.dumps({"summary": {"seconds": 1.0}}))

    def tearDown(self):
        self.directory.cleanup()

    def quietly(self, action):
        with contextlib.redirect_stdout(io.StringIO()):
            action(self.root)

    def test_a_failed_recap_is_left_off_the_sheets_and_scores_zero(self):
        self.quietly(pairs.sheets)
        key = json.loads((self.root / "key.json").read_text())
        self.assertNotIn("turbo-sortformer", key["english-audit"].values())
        self.assertEqual(len(key["english-audit"]), len(pairs.SETTINGS) - 1)
        self.assertEqual(sorted(key["english-audit"]), ["A", "B", "C", "D"])
        self.assertIn("turbo-sortformer", key["onboarding"].values())
        self.assertNotIn("turbo-sortformer", (self.root / "grading/english-audit.md").read_text())

        grades = json.loads((self.root / "grades.json").read_text())
        for letters in grades.values():
            for grade in letters.values():
                grade.update(verdicts=["full"] * len(grade["verdicts"]), supported=[True] * len(grade["supported"]),
                             reopens_settled_issue=False, unsupported_or_garbled_detail=False)
        (self.root / "grades.json").write_text(json.dumps(grades))
        self.quietly(pairs.report)
        row = json.loads((self.root / "report.json").read_text())["english-audit"]["turbo-sortformer"]
        checks = len(pairs.CHECKS["english-audit"]["checks"])
        self.assertTrue(row["failed"])
        self.assertEqual(row["verdicts"], ["wrong_or_absent"] * checks)
        self.assertEqual(row["supported"], [False] * checks)



class RecordFailure(unittest.TestCase):
    """Only an unreadable reply from the recap model is recorded; any other failure stops the run."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.folder = self.root / "english-audit" / "turbo-who"
        self.folder.mkdir(parents=True)

    def tearDown(self):
        self.directory.cleanup()

    def test_an_unreadable_reply_is_recorded(self):
        (self.folder / "stages.json").write_text(json.dumps({"summary": {"status": "failed", "error": "x"}}))
        (self.folder / ".summary.partial.json").write_text(json.dumps({"failed": "summary model returned no JSON object"}))
        with contextlib.redirect_stdout(io.StringIO()):
            pairs.record_failure(self.root, "english-audit", "turbo-who", 1)
        marker = json.loads((self.root / "english-audit/turbo-who.failed.json").read_text())
        self.assertEqual(marker, {"returncode": 1, "reason": "summary: summary model returned no JSON object",
                                  "replies": ".summary.partial.json"})

    def test_a_speech_recognition_failure_stops_the_run(self):
        (self.folder / "stages.json").write_text(json.dumps({"asr": {"status": "failed", "error": "OSError: no weights"}}))
        with self.assertRaises(SystemExit) as stop:
            pairs.record_failure(self.root, "english-audit", "turbo-who", 1)
        self.assertIn("asr: OSError: no weights", str(stop.exception.code))
        self.assertFalse((self.root / "english-audit/turbo-who.failed.json").exists())


if __name__ == "__main__":
    unittest.main()
