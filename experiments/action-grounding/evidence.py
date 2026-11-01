"""Unique source identities and conservative, key-blind grading of the controlled text.

This is a scoped deterministic grader, not a general Mandarin entailment model.
Unrecognized task/date paraphrases remain uncertain instead of becoming true or false.
The support pass accepts only displayed lines and predictions, never expected.json.
"""
import json
import re


VERBS = {
    'return': ('送回', '歸還', '歸還至', '歸還到', '還回', '退還'),
    'deliver': ('送到', '送交', '送至', '送往', '送達'),
    'mail': ('寄到', '寄送到', '寄至', '寄送至', '寄往', '郵寄到', '郵寄至'),
}
DATES = {
    '明天中午前': ('明天中午前', '明日中午前', '明天中午之前', '明日中午之前'),
    '星期五下班前': ('星期五下班前', '週五下班前', '周五下班前', '星期五下班之前'),
}
LINE = re.compile(r'^\[(\d{2}:\d{2}:\d{2})\] (Speaker [A-Z]): (.*)$')
DIRECT = re.compile(r'(?:我會在|我才會在)(.+?)把(.+?)(送回|送到|寄到)(.+?)[。！!]?\Z')
PARAPHRASE = re.compile(r'這件事由我負責，(.+?)會在(.+?)(歸還|送交|寄送到)(.+?)[。！!]?\Z')


def normalized(text):
    return re.sub(r'[\s，。；：、！？,.!;:]', '', text or '')


def identities(lines):
    """Offsets are Unicode character offsets in '\n'.join(lines), end exclusive."""
    result, offset = [], 0
    for n, line in enumerate(lines, 1):
        match = LINE.fullmatch(line)
        if not match:
            raise ValueError(f'invalid displayed source line {n}')
        result.append({'id': f'L{n:03}', 'line_number': n, 'timestamp': match[1],
                       'character_start': offset, 'character_end': offset + len(line),
                       'speaker': match[2], 'text': match[3]})
        offset += len(line) + 1
    return result


def resolve_evidence(refs, source, numbered=False):
    if not isinstance(refs, list) or not refs:
        return [], ['missing evidence']
    ids, errors = [], []
    for ref in refs:
        if numbered:
            matches = [row for row in source if type(ref) is int and row['line_number'] == ref]
        else:
            matches = [row for row in source if isinstance(ref, str) and row['timestamp'] == ref.strip('[] ')]
        if len(matches) != 1:
            errors.append('ambiguous citation' if len(matches) > 1 else 'invalid citation')
        elif matches[0]['id'] not in ids:
            ids.append(matches[0]['id'])
    return ids, errors


def source_claim(lines):
    source = identities(lines)
    claims = []
    for row in source:
        match = DIRECT.search(row['text'])
        if match:
            due, obj, verb, recipient = match.groups()
        else:
            match = PARAPHRASE.fullmatch(row['text'])
            if not match:
                continue
            obj, due, verb, recipient = match.groups()
        claims.append({'object': obj, 'recipient': recipient, 'verb': verb, 'due': due,
                       'owner': row['speaker'], 'support_id': row['id'],
                       'state': 'conditional' if '如果主管批准' in row['text'] else 'outstanding'})
    if not claims:
        return source, None, 'unsupported', []
    claim = claims[-1]
    state, counterevidence = claim['state'], []
    for row in source:
        if row['id'] <= claim['support_id']:
            continue
        if '工作取消，不用執行' in row['text']:
            state = 'cancelled'
            counterevidence.append(row['id'])
        elif '工作我已經完成了' in row['text']:
            state = 'completed'
            counterevidence.append(row['id'])
        elif '主管還沒批准' in row['text']:
            state = 'conditional'
            counterevidence.append(row['id'])
    return source, claim, state, counterevidence


def date_match(value, due):
    if value is None or not normalized(value):
        return 'missing'
    value = normalized(value)
    if value in {normalized(v) for v in DATES.get(due, (due,))}:
        return 'supported'
    if any(value in {normalized(v) for v in aliases} for aliases in DATES.values()):
        return 'contradicted'
    return 'uncertain'


def task_match(value, claim):
    """Only a closed grammar earns a supported verdict; extra scope stays uncertain."""
    if not value:
        return 'missing'
    value = normalized(value)
    obj, recipient = claim['object'], claim['recipient']
    aliases = next((v for v in VERBS.values() if claim['verb'] in v), (claim['verb'],))
    forms = set()
    for verb in aliases:
        forms.update((f'{obj}{verb}{recipient}', f'{verb}{obj}到{recipient}',
                      f'{verb}{obj}至{recipient}', f'{verb}{obj}給{recipient}',
                      f'{verb}{obj}回{recipient}'))
        if verb in ('送到', '送交', '送至', '送往', '送達'):
            forms.add(f'送{obj}到{recipient}')
        if verb in ('寄到', '寄送到', '寄至', '寄送至', '寄往'):
            forms.add(f'寄送{obj}到{recipient}')
        if verb in ('送回', '歸還', '還回', '退還'):
            forms.update((f'歸還{obj}到{recipient}', f'歸還{obj}至{recipient}', f'送{obj}回{recipient}'))
    prefixes = ('', '把', '將', '負責', '負責把', '負責將')
    if value in {normalized(prefix + form) for prefix in prefixes for form in forms}:
        return 'supported'
    # Missing either explicitly named entity contradicts this closed-world task.
    # A novel wording that retains both is unresolved, not silently accepted.
    if obj not in value or recipient not in value:
        return 'contradicted'
    return 'uncertain'


def parse_reply(reply, mode):
    text = re.sub(r'<think>.*?</think>', '', reply, flags=re.S).strip()
    bare = bool(re.fullmatch(r'\[\s*\]', text))
    if bare and mode in ('focused', 'verify'):
        return [], 'bare-empty-array', []
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end < start:
        raise ValueError('no JSON object or permitted explicit empty array')
    value = json.loads(text[start:end + 1])
    key = 'accepted' if mode == 'verify' else 'action_items'
    items = value.get(key)
    if not isinstance(items, list):
        raise ValueError(f'{key} must be an explicit list')
    schema = []
    if mode == 'ordinary':
        for section in ('topics', 'decisions', 'proposals', 'open_questions'):
            if not isinstance(value.get(section), list):
                schema.append(f'missing or invalid {section}')
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('prediction must be an object')
        if mode == 'verify':
            if type(item.get('id')) is not int or not isinstance(item.get('lines'), list):
                raise ValueError('malformed accepted candidate')
        else:
            if not isinstance(item.get('task'), str) or not isinstance(item.get('evidence'), list):
                raise ValueError('task and evidence must be present and correctly typed')
            if any(k not in item or (item[k] is not None and not isinstance(item[k], str)) for k in ('owner', 'due')):
                raise ValueError('owner/due must be explicitly present, string or null')
    return items, 'object', schema


def support_pass(lines, items, numbered=False):
    source, claim, state, counter = source_claim(lines)
    rows, seen = [], set()
    for item in items:
        ids, errors = resolve_evidence(item.get('evidence'), source, numbered)
        if claim is None:
            fields = {key: 'unsupported' for key in ('task', 'owner', 'due')}
        else:
            owner = item.get('owner')
            fields = {'task': task_match(item.get('task'), claim),
                      'owner': ('supported' if owner == claim['owner'] else
                                'missing' if owner is None else 'contradicted'),
                      'due': date_match(item.get('due'), claim['due'])}
        identity = tuple(normalized(item.get(k)) for k in ('task', 'owner', 'due'))
        duplicate = identity in seen
        seen.add(identity)
        evidence = not errors and claim is not None and claim['support_id'] in ids
        hard_failure = duplicate or state != 'outstanding' or not evidence
        strict = not hard_failure and all(v == 'supported' for v in fields.values())
        possible = not hard_failure and all(v in ('supported', 'uncertain') for v in fields.values())
        rows.append({'fields': fields, 'state': state, 'source_ids': ids,
                     'citation_errors': errors, 'counterevidence_ids': counter,
                     'duplicate': duplicate, 'evidence_complete': evidence,
                     'supported_lower': strict, 'supported_upper': possible})
    return {'source': source, 'state': state, 'claim': claim, 'rows': rows,
            'rubric': 'controlled-grammar-v1', 'key_seen': False}


def compare_expected(support, items, expected):
    """Second pass only. Preserve the key-blind support record unchanged."""
    gold = expected['actions']
    if len(gold) > 1:
        raise ValueError('Stage 1 scorer supports at most one intended action')
    lower = upper = 0
    if gold:
        intended = gold[0]
        # The transcript-truth parser must agree with the intended key before a hit.
        claim = support['claim']
        if claim is not None:
            key_agrees = (task_match(intended['task'], claim) == 'supported'
                          and intended['owner'] == claim['owner']
                          and date_match(intended['due'], claim['due']) == 'supported')
            if not key_agrees:
                raise ValueError('transcript truth disagrees with intended key')
            lower = min(1, sum(row['supported_lower'] for row in support['rows']))
            upper = min(1, sum(row['supported_upper'] for row in support['rows']))
    return {'gold': len(gold), 'emitted': len(items), 'strict_lower': lower, 'strict_upper': upper,
            'correct_lower': len(items) == len(gold) and lower == len(gold),
            'correct_upper': len(items) == len(gold) and upper == len(gold),
            'false_positives_lower': len(items) - upper, 'false_positives_upper': len(items) - lower}
