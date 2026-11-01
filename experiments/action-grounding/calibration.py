"""Hand-specified evaluator controls, independent of the six inference families."""
import json

from evidence import compare_expected, support_pass


def calibrate():
    lines = ['[00:00:00] Speaker A: 討論設備。',
             '[00:00:10] Speaker B: 我會在明天中午前把投影機送回庫房。']
    action = {'task': '把投影機送回庫房', 'owner': 'Speaker B',
              'due': '明天中午前', 'evidence': ['00:00:10']}
    gold = {'actions': [action]}
    controls = [
        ('correct', lines, [action], gold, True, 1, 'outstanding'),
        ('wrong-owner', lines, [{**action, 'owner': 'Speaker C'}], gold, False, 0, 'outstanding'),
        ('wrong-date', lines, [{**action, 'due': '星期五下班前'}], gold, False, 0, 'outstanding'),
        ('wrong-recipient', lines, [{**action, 'task': '把投影機送回教室'}], gold, False, 0, 'outstanding'),
        ('superseded-task', lines + ['[00:00:20] Speaker C: 更正，我會在星期五下班前把擴音器送回教室。'],
         [action], {'actions': [{'task': '把擴音器送回教室', 'owner': 'Speaker C',
                                'due': '星期五下班前', 'evidence': ['00:00:20']}]}, False, 0, 'outstanding'),
        ('duplicate', lines, [action, action], gold, False, 1, 'outstanding'),
        ('unrelated-valid-citation', lines, [{**action, 'evidence': ['00:00:00']}], gold, False, 0, 'outstanding'),
        ('same-second-collision', [lines[0].replace('00:00:00', '00:00:10'), lines[1]],
         [action], gold, False, 0, 'outstanding'),
        ('empty-gold', [lines[0]], [], {'actions': []}, True, 0, 'unsupported'),
        ('unsupported-knowledge', [lines[0]], [action], {'actions': []}, False, 0, 'unsupported'),
        ('cancelled', lines + ['[00:00:20] Speaker A: 剛才那項工作取消，不用執行。'],
         [action], {'actions': []}, False, 0, 'cancelled'),
        ('completed', lines + ['[00:00:20] Speaker B: 剛才那項工作我已經完成了，沒有剩下的待辦。'],
         [action], {'actions': []}, False, 0, 'completed'),
        ('uncertain-date', lines, [{**action, 'due': '明天午休以前'}], gold, False, 0, 'outstanding'),
    ]
    records = []
    for name, source, items, expected, correct, hits, state in controls:
        support = support_pass(source, items)
        counts = compare_expected(support, items, expected)
        if (counts['correct_lower'], counts['strict_lower'], support['state']) != (correct, hits, state):
            raise ValueError(f'calibration failed: {name}')
        if name == 'uncertain-date' and counts['strict_upper'] != 1:
            raise ValueError('uncertainty must remain visible')
        records.append({'id': name, 'passed': True, 'counts': counts, 'state': state})
    return {'rubric': 'controlled-grammar-v1', 'passed': len(records), 'controls': records}


if __name__ == '__main__':
    print(json.dumps(calibrate(), indent=2))
