"""Exercise the recognizer memory comparison without running a model (#54)."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parents[2] / "experiments/synthetic-call"
sys.path.insert(0, str(HERE))
import recognizer_memory as memory  # noqa: E402

TIME = """       10.50 real         9.00 user         1.00 sys
          3774414848  maximum resident set size
                   0  average shared memory size
          6696701792  peak memory footprint
"""


class Figures(unittest.TestCase):
    def test_reads_both_figures_from_time_and_tabulates_them_with_the_mlx_peak(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "short"
            folder.mkdir()
            (folder / "uncapped.time").write_text(TIME)
            (folder / "uncapped.json").write_text(json.dumps({"elapsed_seconds": 9.6, "mlx_peak_bytes": 4_000_000_000}))
            (folder / "capped.json").write_text(json.dumps({"elapsed_seconds": 1, "mlx_peak_bytes": 1}))  # no .time
            self.assertEqual(memory.time_figures(folder / "uncapped.time"),
                             {"max_rss": 3774414848, "footprint": 6696701792})
            lines = memory.table(tmp).splitlines()
            self.assertEqual(lines[2:], ["| short | uncapped | 10 | 3.77 | 6.70 | 4.00 |"])

    def test_long_recording_repeats_the_mandarin_calls_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            for index, name in enumerate(memory.MANDARIN):
                (Path(tmp) / name).mkdir()
                sf.write(Path(tmp) / name / "call.wav", np.full(16000, index, np.int16), 16000, subtype="PCM_16")
            out = Path(tmp) / "long.wav"
            seconds = memory.long_recording(tmp, out, minutes=10 / 60)
            self.assertEqual(seconds, 16)  # two rounds of eight one-second calls reach ten seconds
            samples, rate = sf.read(out, dtype="float32")
            self.assertEqual((rate, len(samples)), (16000, 16 * 16000))
            self.assertEqual(sf.info(out).subtype, "FLOAT")
            self.assertEqual(samples[16000 * 9], samples[16000])


class EntryPoint(unittest.TestCase):
    def test_refuses_bad_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = lambda *a: subprocess.run([HERE / "recognizer_memory.sh", *a], capture_output=True, text=True)
            self.assertEqual(run(tmp).returncode, 2)
            self.assertIn("absolute", run(tmp, "relative").stderr)
            self.assertEqual(run(tmp, str(HERE / "inside")).returncode, 2)
            self.assertFalse((HERE / "inside").exists())


if __name__ == "__main__":
    unittest.main()
