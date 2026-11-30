"""The Audio8 rerun script's step bookkeeping, with fake steps instead of the experiments."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[2] / "experiments/synthetic-call/audio8_rerun.sh"
# Exits 1, as collection_run.sh does when a step of its own fails, until the test makes it succeed.
FAKE_STEP = '#!/bin/bash\n[[ -e "$(dirname "$0")/ok" ]] || exit 1\nmkdir -p "$2"\n'


class StepBookkeeping(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        tmp = Path(self.directory.name)
        self.synth = tmp / "root/experiments/synthetic-call"
        self.synth.mkdir(parents=True)
        shutil.copy(SCRIPT, self.synth)
        self.fake(self.synth / "collection_run.sh", FAKE_STEP)
        bin_ = tmp / "bin"
        bin_.mkdir()
        self.fake(bin_ / "uv", "#!/bin/bash\nexit 0\n")  # the collection check passes
        self.env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"}
        self.fixtures, self.out = tmp / "fixtures", tmp / "out"
        self.fixtures.mkdir()

    def tearDown(self):
        self.directory.cleanup()

    @staticmethod
    def fake(path, text):
        path.write_text(text)
        path.chmod(0o755)

    def run_script(self, *steps):
        return subprocess.run([self.synth / "audio8_rerun.sh", self.fixtures, self.out, *steps],
                              capture_output=True, text=True, env=self.env)

    def test_a_failed_step_is_not_marked_done_and_reruns(self):
        done = self.run_script("collection", "turbo-pause")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertFalse((self.out / "collection.done").exists())
        self.assertIn("Failed steps: collection turbo-pause.", done.stderr)
        self.assertIn("turbo-pause needs the collection step's split output", done.stderr)

        (self.synth / "ok").touch()
        done = self.run_script("collection")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("already done", done.stdout)
        self.assertTrue((self.out / "collection.done").exists())
        self.assertIn("already done, skipping", self.run_script("collection").stdout)

    def test_a_step_that_needs_a_new_folder_moves_a_failed_attempt_aside(self):
        (self.out / "turbo-pause").mkdir(parents=True)
        (self.out / "turbo-pause" / "check.json").write_text("{}")
        (self.out / "collection.done").touch()
        done = self.run_script("turbo-pause")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("moved the failed attempt aside", done.stdout)
        aside = [p for p in self.out.iterdir() if p.name.startswith("turbo-pause.failed-")]
        self.assertEqual(len(aside), 1)
        self.assertTrue((aside[0] / "check.json").exists())
        self.assertFalse((self.out / "turbo-pause").exists())  # the fake uv writes nothing
        self.assertTrue((self.out / "turbo-pause.done").exists())


if __name__ == "__main__":
    unittest.main()
