import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prepare import prepare
from run import checked_path, invoke, jobs, run_split


class BoundedRunner(unittest.TestCase):
    def test_frozen_matrix_has_78_calls_per_split_and_positive_verifiers_first(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'pack'
            prepare(root)
            manifest = json.loads((root / 'manifest.json').read_text())
            for split in ('development', 'holdout'):
                planned = jobs(manifest, split)
                self.assertEqual(len(planned), 78)
                self.assertEqual(len({job['id'] for job in planned}), 78)
                self.assertTrue(all(job['id'].endswith('/positive') for job in planned[:3]))
                self.assertTrue(all('expected' not in json.dumps(job) for job in planned))

    def test_timeout_preserves_partial_log_and_never_becomes_empty_success(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            result = invoke([sys.executable, '-u', '-c', 'import time;print("partial");time.sleep(10)'],
                            folder, .2, monitor=lambda: {'level': 1})
            self.assertEqual(result['status'], 'timeout')
            self.assertIn('partial', (folder / 'stage.log').read_text())
            self.assertLess(result['wall_seconds'], 3)
            self.assertFalse((folder / 'parsed.json').exists())

    def test_failed_process_is_not_success(self):
        with tempfile.TemporaryDirectory() as temp:
            result = invoke([sys.executable, '-c', 'raise SystemExit(7)'], Path(temp), 5,
                            monitor=lambda: {'level': 1})
            self.assertEqual((result['status'], result['exit_code']), ('process-failed', 7))

    def test_artifact_symlink_cannot_escape_root(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'root'
            root.mkdir()
            (root / 'escape').symlink_to(Path(temp))
            with self.assertRaises(ValueError):
                checked_path(root, 'escape/foreign.json')

    def test_closed_matrix_refuses_further_model_work(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'matrix-status.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'matrix is closed'):
                run_split(root, 'development')


if __name__ == '__main__':
    unittest.main()
