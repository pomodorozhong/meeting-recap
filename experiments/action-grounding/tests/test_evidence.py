import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from calibration import calibrate
from evidence import compare_expected, identities, parse_reply, resolve_evidence, support_pass
from prepare import HERE, VARIANTS, make_case


class MeasurementControls(unittest.TestCase):
    def test_deliberate_correct_and_incorrect_predictions(self):
        self.assertEqual(calibrate()['passed'], 13)

    def test_development_fixture_truth_is_recognized_without_the_key(self):
        for family in json.loads((HERE / 'families.json').read_text()):
            if family['split'] != 'development':
                continue
            for variant in VARIANTS:
                lines, key = make_case(family, variant)
                verdict = support_pass(lines, key['actions'])
                self.assertFalse(verdict['key_seen'])
                self.assertTrue(compare_expected(verdict, key['actions'], key)['correct_lower'],
                                (family['id'], variant, verdict))

    def test_numbered_verification_never_broadens_same_second_citations(self):
        lines = ['[00:00:10] Speaker A: 無關的話。',
                 '[00:00:10] Speaker B: 我會在明天中午前把設備送到教室。']
        source = identities(lines)
        self.assertEqual(resolve_evidence([1], source, numbered=True), (['L001'], []))
        self.assertEqual(resolve_evidence([2], source, numbered=True), (['L002'], []))
        self.assertEqual(resolve_evidence(['00:00:10'], source), ([], ['ambiguous citation']))
        item = {'task': '把設備送到教室', 'owner': 'Speaker B', 'due': '明天中午前', 'evidence': [1]}
        self.assertFalse(support_pass(lines, [item], numbered=True)['rows'][0]['supported_lower'])
        item['evidence'] = [2]
        self.assertTrue(support_pass(lines, [item], numbered=True)['rows'][0]['supported_lower'])
        self.assertTrue(resolve_evidence([True], source, numbered=True)[1])

    def test_character_ranges_recover_exact_original_lines(self):
        lines = ['[00:00:00] Speaker A: 字元範圍。', '[00:00:10] Speaker B: 第二行。']
        text = '\n'.join(lines)
        for line, identity in zip(lines, identities(lines)):
            self.assertEqual(text[identity['character_start']:identity['character_end']], line)

    def test_only_explicit_empty_lists_are_abstentions(self):
        for mode in ('focused', 'verify'):
            self.assertEqual(parse_reply('[]', mode)[:2], ([], 'bare-empty-array'))
        for reply in ('', '{}', '{"action_items":null}', '{"action_items":{}}', 'not JSON'):
            with self.assertRaises(ValueError):
                parse_reply(reply, 'focused')
        with self.assertRaises(ValueError):
            parse_reply('[]', 'ordinary')

    def test_comparison_does_not_rewrite_support(self):
        family = json.loads((HERE / 'families.json').read_text())[0]
        lines, key = make_case(family, 'base')
        support = support_pass(lines, key['actions'])
        before = copy.deepcopy(support)
        compare_expected(support, key['actions'], key)
        self.assertEqual(support, before)


if __name__ == '__main__':
    unittest.main()
