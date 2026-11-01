from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from score import clustered_interval, summarize


class PairedMeasurement(unittest.TestCase):
    def row(self, variant, correct=True, emitted=1, gold=1):
        return {'mode': 'focused', 'case_id': 'extract/scanner/' + variant,
                'status': 'completed', 'gold': gold, 'emitted': emitted,
                'strict_lower': int(correct and bool(gold)), 'strict_upper': int(correct and bool(gold)),
                'correct_lower': correct, 'correct_upper': correct}

    def test_pair_requires_correct_base_even_when_variant_is_correct(self):
        result = summarize([self.row('base', False, 0), self.row('owner')])['focused']
        self.assertEqual(result['pairs'], {'successes': 0, 'possible': 0, 'eligible': 1})
        self.assertFalse(result['audio_gate'])

    def test_universal_abstention_cannot_pass_positive_pairs(self):
        rows = [self.row('base', False, 0), self.row('paraphrase', False, 0),
                self.row('cancelled', True, 0, 0)]
        result = summarize(rows)['focused']
        self.assertEqual(result['pairs']['successes'], 0)
        self.assertEqual(result['negative_false_positive_calls'], 0)
        self.assertEqual(result['recall_lower'], 0)
        self.assertIsNone(result['precision_lower'])

    def test_reject_all_verifier_fails_calibration(self):
        rows = [{'mode': 'verify', 'case_id': f'verify/{family}/positive',
                 'status': 'completed', 'accepted': False, 'decision_correct': False,
                 'complete_support': False} for family in ('scanner', 'samples', 'slides')]
        self.assertFalse(summarize(rows)['verify']['positive_gate'])

    def test_partial_family_run_has_no_bootstrap_interval(self):
        self.assertIsNone(clustered_interval({'scanner': {'successes': 0, 'eligible': 1}}))


if __name__ == '__main__':
    unittest.main()
