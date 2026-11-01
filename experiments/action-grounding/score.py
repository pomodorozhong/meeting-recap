"""Separate key-blind support judgments from intended-answer comparisons and paired counts."""
import argparse
from collections import Counter
import itertools
import json
from pathlib import Path

from evidence import compare_expected, support_pass
from run import checked_path, completed_results, load, sha, verify_inputs, write


def support(root, split):
    meta = verify_inputs(root)
    rows = []
    for result in completed_results(root, meta):
        if result['split'] != split:
            continue
        folder = checked_path(root, 'runs/' + result['id'])
        entry = {'id': result['id'], 'case_id': result['case_id'], 'mode': result['mode'],
                 'status': result['status'], 'result_sha256': sha(folder / 'result.json')}
        if result['status'] == 'completed':
            parsed = load(folder / 'parsed.json')
            if result['mode'] == 'verify':
                candidates = load(folder / 'candidates.json')
                items = [{**candidates[row['id'] - 1], 'evidence': row['lines']} for row in parsed]
            else:
                items = parsed
            entry.update(items=items, judgment=support_pass(load(folder / 'lines.json'), items,
                                                          numbered=result['mode'] == 'verify'))
        rows.append(entry)
    destination = root / f'{split}-support.json'
    write(destination, {'schema': 1, 'experiment_sha256': sha(root / 'experiment.json'),
                        'key_seen': False, 'rows': rows})
    return {'support_rows': len(rows), 'artifact': destination.name}


def clustered_interval(family_counts):
    """Enumerate the small family bootstrap; no variant is an independent sample."""
    values = list(family_counts.values())
    if len(values) < 3:
        return None
    rates = sorted(sum(v['successes'] for v in draw) / sum(v['eligible'] for v in draw)
                   for draw in itertools.product(values, repeat=len(values)))
    # With three clusters these percentile bounds are deliberately coarse.
    return {'method': 'exact family bootstrap percentile (descriptive, only three families)',
            'families': len(values), 'lower': rates[int(.025 * (len(rates) - 1))],
            'upper': rates[int(.975 * (len(rates) - 1))]}


def summarize(rows):
    aggregate = {}
    for mode in ('ordinary', 'focused'):
        selected = [row for row in rows if row['mode'] == mode]
        by_case = {row['case_id']: row for row in selected}
        counts = Counter()
        families, variants = {}, {}
        for row in selected:
            for key in ('gold', 'emitted', 'strict_lower', 'strict_upper'):
                counts[key] += row[key]
            counts['attempts'] += 1
            counts['failed'] += row['status'] != 'completed'
            counts['schema_errors'] += bool(row.get('schema_errors')) or row['status'] == 'parse-failed'
            counts['bare_empty_arrays'] += row.get('reply_format') == 'bare-empty-array'
            if row['gold'] == 0:
                counts['negative_calls'] += 1
                counts['negative_false_positive_calls'] += row['emitted'] > 0
                counts['negative_failed_calls'] += row['status'] != 'completed'
            else:
                counts['positive_calls'] += 1
                counts['positive_correct_lower'] += row['correct_lower']
                counts['positive_correct_upper'] += row['correct_upper']
                counts['intended_fields'] += 3
                counts['supported_fields'] += row.get('supported_fields', 0)
            family, variant = row['case_id'].split('/')[1:]
            if variant == 'base':
                continue
            base = by_case.get(f'extract/{family}/base')
            if base is None:
                continue
            group = families.setdefault(family, {'successes': 0, 'possible': 0, 'eligible': 0})
            category = variants.setdefault(variant, {'successes': 0, 'possible': 0, 'eligible': 0})
            for target in (group, category):
                target['eligible'] += 1
                target['successes'] += base['correct_lower'] and row['correct_lower']
                target['possible'] += base['correct_upper'] and row['correct_upper']
        hit, possible, emitted, gold = (counts[k] for k in ('strict_lower', 'strict_upper', 'emitted', 'gold'))
        eligible = sum(v['eligible'] for v in families.values())
        successes = sum(v['successes'] for v in families.values())
        aggregate[mode] = {**dict(counts), 'precision_lower': hit / emitted if emitted else None,
                           'precision_upper': possible / emitted if emitted else None,
                           'recall_lower': hit / gold if gold else None,
                           'recall_upper': possible / gold if gold else None,
                           'pairs': {'successes': successes, 'possible': sum(v['possible'] for v in families.values()),
                                     'eligible': eligible}, 'families': families, 'variants': variants,
                           'family_interval': clustered_interval(families),
                           'audio_gate': eligible == 27 and successes / eligible >= .9 and counts['failed'] == 0
                                         and counts['negative_false_positive_calls'] == 0}
    verifier = [row for row in rows if row['mode'] == 'verify']
    categories = {}
    for row in verifier:
        category = row['case_id'].split('/')[-1]
        target = categories.setdefault(category, {'calls': 0, 'accepted': 0, 'decision_correct': 0,
                                                   'complete_support': 0, 'failed': 0})
        target['calls'] += 1
        target['accepted'] += row['accepted']
        target['decision_correct'] += row['decision_correct']
        target['complete_support'] += row['complete_support']
        target['failed'] += row['status'] != 'completed'
    positives = categories.get('positive', {})
    aggregate['verify'] = {'categories': categories, 'positive_gate': positives.get('complete_support') == 3,
                           'failed': sum(row['status'] != 'completed' for row in verifier),
                           'bare_empty_arrays': sum(row.get('reply_format') == 'bare-empty-array' for row in verifier)}
    return aggregate


def score(root, split, output_name=None):
    meta = verify_inputs(root)
    runs = {row['id']: row for row in completed_results(root, meta)}
    packet = load(root / f'{split}-support.json')
    if packet['experiment_sha256'] != sha(root / 'experiment.json') or packet['key_seen']:
        raise ValueError('support packet does not describe this experiment')
    rows = []
    for review in packet['rows']:
        folder = checked_path(root, 'runs/' + review['id'])
        if sha(folder / 'result.json') != review['result_sha256']:
            raise ValueError('result changed after support pass')
        run = runs[review['id']]
        key = load(checked_path(root, 'probes/' + review['case_id'] + '/expected.json'))
        row = {k: review[k] for k in ('id', 'case_id', 'mode', 'status')}
        row.update({k: run[k] for k in ('reply_format', 'schema_errors', 'wall_seconds', 'mlx_peak_bytes',
                                      'max_rss_bytes', 'peak_footprint_bytes') if k in run})
        good = review['status'] == 'completed'
        items = review.get('items', [])
        if review['mode'] == 'verify':
            accepted = bool(items)
            row.update(accepted=accepted, expected_accept=bool(key['accepted_ids']),
                       decision_correct=good and accepted == bool(key['accepted_ids']),
                       complete_support=good and accepted and review['judgment']['rows'][0]['supported_lower'])
        elif good:
            row.update(compare_expected(review['judgment'], items, key))
            row['supported_fields'] = min(3, max((sum(v == 'supported' for v in it['fields'].values())
                                                 for it in review['judgment']['rows']), default=0)) if key['actions'] else 0
            row['uncertain_fields'] = sum(v == 'uncertain' for it in review['judgment']['rows'] for v in it['fields'].values())
        else:
            row.update(gold=len(key['actions']), emitted=0, strict_lower=0, strict_upper=0,
                       correct_lower=False, correct_upper=False, supported_fields=0)
        rows.append(row)
    output = {'schema': 1, 'split': split, 'support_sha256': sha(root / f'{split}-support.json'),
              'experiment_sha256': sha(root / 'experiment.json'), 'rubric': 'controlled-grammar-v1',
              'reporting_source_sha256': sha(Path(__file__)),
              'planned': 78, 'attempted': len(rows), 'rows': rows, 'aggregate': summarize(rows)}
    write(checked_path(root, output_name or f'{split}-scores.json'), output)
    return output['aggregate']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('support', 'score'))
    parser.add_argument('root', type=Path)
    parser.add_argument('--split', choices=('development', 'holdout'), required=True)
    parser.add_argument('--output', help='fresh result filename for a separately recorded reporting replay')
    args = parser.parse_args()
    if args.command == 'support' and args.output:
        parser.error('--output is only valid for a scoring replay')
    output = (support(args.root.resolve(), args.split) if args.command == 'support'
              else score(args.root.resolve(), args.split, args.output))
    print(json.dumps(output, ensure_ascii=False, indent=2))
