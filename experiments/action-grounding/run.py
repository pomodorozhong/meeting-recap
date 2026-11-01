"""Serial, bounded, immutable Stage 1 inference. Expected keys never enter a model call."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time

from calibration import calibrate
from evidence import parse_reply
from prepare import prepare

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PIPE = REPO / 'experiments/pipelines/whisper-sortformer'


def load(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    with path.open('x') as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write('\n')


def now():
    return datetime.now(timezone.utc).isoformat()


def check_external(path):
    path = path.resolve()
    if any((p / '.git').exists() for p in (path, *path.parents)):
        raise ValueError('benchmark outputs must be outside Git')
    return path


def checked_path(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('artifact path escapes the benchmark')
    return path


def jobs(manifest, split):
    selected = [c for c in manifest['cases'] if c['split'] == split]
    # Known positives run first; rotate extractor order without changing model settings.
    ordered = sorted(selected, key=lambda c: (not (c['id'].startswith('verify/') and c['id'].endswith('/positive')), c['id']))
    output = []
    for n, case in enumerate(ordered):
        modes = ['verify'] if case['id'].startswith('verify/') else (['ordinary', 'focused'] if n % 2 else ['focused', 'ordinary'])
        for mode in modes:
            output.append({'id': case['id'] + ('' if mode == 'verify' else '/' + mode),
                           'case_id': case['id'], 'split': split, 'mode': mode})
    return output


def initialize(root):
    root = check_external(root)
    if root.exists():
        raise ValueError('output exists; choose a fresh experiment ID')
    dirty = subprocess.check_output(['git', 'status', '--porcelain', '--', str(HERE), str(PIPE)], cwd=REPO, text=True)
    if dirty:
        raise ValueError('commit experiment and pipeline sources before preparing inference')
    result = calibrate()
    root.mkdir(parents=True)
    prepare(root / 'probes')
    code = root / 'code'
    code.mkdir()
    paths = []
    for folder, sources in [('grounding', [p for p in HERE.rglob('*') if p.is_file() and p.suffix in ('.py', '.json')]),
                            ('pipeline', [*PIPE.glob('*.py'), PIPE / 'uv.lock', PIPE / 'pyproject.toml',
                                          PIPE / '.python-version', PIPE / 'Package.resolved'])]:
        base = HERE if folder == 'grounding' else PIPE
        for source in sources:
            target = code / folder / source.relative_to(base)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            paths.append({'path': str(target.relative_to(root)), 'sha256': sha(target)})
    python = PIPE / '.venv/bin/python'
    env = subprocess.check_output([str(python), '-c',
        'import importlib.metadata as m,json,platform;print(json.dumps({"python":platform.python_version(),'
        '"platform":platform.platform(),"packages":{d.metadata["Name"]:d.version for d in m.distributions()}}))'], text=True)
    write(root / 'calibration.json', result)
    cases = load(root / 'probes/manifest.json')
    write(root / 'experiment.json', {
        'schema': 1, 'created_utc': now(), 'code_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip(),
        'source_files': paths, 'probes_manifest_sha256': sha(root / 'probes/manifest.json'),
        'calibration_sha256': sha(root / 'calibration.json'), 'environment': json.loads(env),
        'python': str(python), 'invocation_seconds': 120, 'matrix_seconds': 7200,
        'model': 'mlx-community/Qwen3.5-9B-4bit', 'revision': '8b2b98c00a6b4d291155e4890773ca8f769aee53',
        'jobs': jobs(cases, 'development') + jobs(cases, 'holdout')})
    (root / 'runs').mkdir()
    (root / 'batches').mkdir()
    return {'prepared': True, 'jobs': 156, 'calibration_controls': result['passed']}


def verify_inputs(root):
    meta = load(root / 'experiment.json')
    for entry in meta['source_files']:
        if sha(checked_path(root, entry['path'])) != entry['sha256']:
            raise ValueError('frozen source changed')
    if sha(root / 'probes/manifest.json') != meta['probes_manifest_sha256']:
        raise ValueError('probe manifest changed')
    if sha(root / 'calibration.json') != meta['calibration_sha256']:
        raise ValueError('calibration changed')
    for case in load(root / 'probes/manifest.json')['cases']:
        for key, digest in case.items():
            if key.endswith('_sha256'):
                if sha(checked_path(root, 'probes/' + case['id'] + '/' + key[:-7] + '.json')) != digest:
                    raise ValueError('fixture changed: ' + case['id'])
    return meta


def pressure():
    try:
        output = subprocess.check_output(['/usr/sbin/sysctl', '-n', 'kern.memorystatus_vm_pressure_level'], text=True, timeout=5)
        return {'level': int(output.strip())}
    except (subprocess.SubprocessError, ValueError, OSError) as exc:
        return {'level': None, 'unavailable': type(exc).__name__}


def stop_group(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def time_stats(path):
    text = path.read_text() if path.exists() else ''
    result = {}
    for key, label in [('max_rss_bytes', 'maximum resident set size'), ('peak_footprint_bytes', 'peak memory footprint')]:
        match = re.search(r'(\d+)\s+' + label, text)
        if match:
            result[key] = int(match[1])
    return result


def invoke(command, folder, timeout, monitor=pressure):
    started = time.monotonic()
    status, samples, high, code = 'completed', [], 0, None
    with (folder / 'stage.log').open('x') as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, cwd=folder,
                                   env={**os.environ, 'HF_HUB_OFFLINE': '1', 'TOKENIZERS_PARALLELISM': 'false'},
                                   start_new_session=True)
        try:
            while process.poll() is None:
                elapsed = time.monotonic() - started
                if elapsed >= timeout:
                    status = 'timeout'
                    stop_group(process)
                    break
                sample = {'seconds': round(elapsed, 3), **monitor()}
                samples.append(sample)
                if sample['level'] is None:
                    status = 'monitor-unavailable'
                    stop_group(process)
                    break
                high = high + 1 if sample['level'] is not None and sample['level'] > 1 else 0
                if high >= 3:
                    status = 'memory-pressure'
                    stop_group(process)
                    break
                try:
                    process.wait(timeout=min(2, max(.01, timeout - elapsed)))
                except subprocess.TimeoutExpired:
                    pass
            code = process.wait()
        except BaseException:
            stop_group(process)
            raise
    if status == 'completed' and code:
        status = 'process-failed'
    return {'status': status, 'exit_code': code, 'wall_seconds': time.monotonic() - started, 'memory_pressure': samples}


def run_one(root, job, meta, timeout):
    folder = checked_path(root, 'runs/' + job['id'])
    folder.mkdir(parents=True, exist_ok=False)
    source = checked_path(root, 'probes/' + job['case_id'])
    for name in ('lines.json', 'candidates.json'):
        if (source / name).exists():
            shutil.copyfile(source / name, folder / name)
    command = ['/usr/bin/time', '-l', '-o', str(folder / 'stage.time'), meta['python'],
               str(root / 'code/pipeline/summary_stage.py'), str(folder / 'lines.json'), str(folder / 'raw.json')]
    if job['mode'] == 'focused':
        command.append('--actions-only')
    elif job['mode'] == 'verify':
        command.extend(['--verify-actions', str(folder / 'candidates.json')])
    write(folder / 'attempt.json', {'job': job, 'started_utc': now(), 'command': command,
                                   'lines_sha256': sha(folder / 'lines.json'), 'timeout_seconds': timeout})
    result = {**job, **invoke(command, folder, timeout), **time_stats(folder / 'stage.time')}
    if result['status'] == 'completed':
        try:
            raw = load(folder / 'raw.json')
            if (raw['model'], raw['model_revision'], raw['max_tokens'], raw['decoding'], raw['thinking']) != (
                    meta['model'], meta['revision'], 4096, 'greedy', False):
                raise ValueError('model configuration changed')
            parsed, reply_format, schema_errors = parse_reply(raw['replies'][-1]['reply'], job['mode'])
            if job['mode'] == 'verify':
                seen = set()
                for item in parsed:
                    if item['id'] != 1 or item['id'] in seen:
                        raise ValueError('invalid or repeated verifier candidate ID')
                    seen.add(item['id'])
            write(folder / 'parsed.json', parsed)
            result.update(reply_format=reply_format, schema_errors=schema_errors,
                          mlx_peak_bytes=raw.get('mlx_peak_bytes'),
                          generation_seconds=sum(reply['seconds'] for reply in raw['replies']))
        except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
            result.update(status='parse-failed', error=str(exc))
    result['files'] = {p.name: sha(p) for p in folder.iterdir() if p.is_file()}
    write(folder / 'result.json', result)
    return result


def completed_results(root, meta):
    results = []
    for job in meta['jobs']:
        folder = checked_path(root, 'runs/' + job['id'])
        if not folder.exists():
            continue
        if not (folder / 'result.json').exists():
            raise ValueError('incomplete attempt preserved; choose a new experiment rather than reuse it: ' + job['id'])
        result = load(folder / 'result.json')
        for name, digest in result['files'].items():
            if sha(checked_path(folder, name)) != digest:
                raise ValueError('saved result changed: ' + job['id'])
        results.append(result)
    return results


def freeze_holdout(root):
    meta = verify_inputs(root)
    results = completed_results(root, meta)
    if sum(row['split'] == 'development' for row in results) != 78:
        raise ValueError('finish or explicitly record every development attempt before freezing holdout')
    if any(row['split'] == 'holdout' for row in results):
        raise ValueError('holdout already started')
    write(root / 'holdout-freeze.json', {'frozen_utc': now(), 'experiment_sha256': sha(root / 'experiment.json'),
                                       'policy': 'original prompts and controlled-grammar-v1 unchanged; no repair arm',
                                       'development_results': {row['id']: sha(root / 'runs' / row['id'] / 'result.json') for row in results}})
    return {'holdout_frozen': True}


def run_split(root, split):
    if (root / 'matrix-status.json').exists():
        raise ValueError('matrix is closed; preserve it and register a fresh experiment before more inference')
    meta = verify_inputs(root)
    results = completed_results(root, meta)
    if pressure()['level'] is None:
        raise ValueError('macOS memory-pressure monitoring is unavailable; resolve access before inference')
    if split == 'holdout':
        frozen = load(root / 'holdout-freeze.json')
        if frozen['experiment_sha256'] != sha(root / 'experiment.json'):
            raise ValueError('holdout freeze does not match this experiment')
        for name, digest in frozen['development_results'].items():
            if sha(root / 'runs' / name / 'result.json') != digest:
                raise ValueError('development result changed after freeze')
    batch_id = str(time.time_ns())
    lock = root / '.running'
    descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.write(descriptor, str(os.getpid()).encode())
    os.close(descriptor)
    if not (root / 'budget.json').exists():
        write(root / 'budget.json', {'started_utc': now(), 'deadline_epoch': time.time() + meta['matrix_seconds']})
    deadline = load(root / 'budget.json')['deadline_epoch']
    started = time.monotonic()
    reason = 'split-complete'
    done = {row['id'] for row in results}
    try:
        for job in meta['jobs']:
            if job['split'] != split or job['id'] in done:
                continue
            remaining = deadline - time.time()
            if remaining <= 0:
                reason = 'matrix-time-budget'
                break
            result = run_one(root, job, meta, min(meta['invocation_seconds'], remaining))
            print(json.dumps({'id': job['id'], 'status': result['status'], 'seconds': round(result['wall_seconds'], 2)}), flush=True)
            if result['status'] in ('memory-pressure', 'process-failed', 'monitor-unavailable'):
                reason = result['status']
                break
    finally:
        write(root / 'batches' / (batch_id + '.json'), {'split': split, 'wall_seconds': time.monotonic() - started, 'reason': reason})
        lock.unlink()
    return {'split': split, 'reason': reason}


def close_matrix(root):
    """Seal every planned cell, including cells left unrun by a resource stop."""
    if (root / '.running').exists():
        raise ValueError('cannot close a running matrix')
    meta = verify_inputs(root)
    results = {row['id']: row for row in completed_results(root, meta)}
    batches = sorted((root / 'batches').glob('*.json'))
    reason = load(batches[-1])['reason'] if batches else 'not-started'
    cells = []
    for job in meta['jobs']:
        result = results.get(job['id'])
        cells.append({**job, 'status': result['status'] if result else 'not-run',
                      **({'result_sha256': sha(root / 'runs' / job['id'] / 'result.json')} if result else {'reason': reason})})
    write(root / 'matrix-status.json', {'schema': 1, 'closed_utc': now(), 'reason': reason,
                                       'experiment_sha256': sha(root / 'experiment.json'),
                                       'reporting_source_sha256': sha(Path(__file__)), 'cells': cells})
    from collections import Counter
    return {'closed': True, 'reason': reason, 'statuses': dict(Counter(c['status'] for c in cells))}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('init', 'run', 'freeze-holdout', 'status', 'close'))
    parser.add_argument('root', type=Path)
    parser.add_argument('--split', choices=('development', 'holdout'), default='development')
    args = parser.parse_args()
    root = check_external(args.root)
    if args.command == 'init':
        output = initialize(root)
    elif args.command == 'freeze-holdout':
        output = freeze_holdout(root)
    elif args.command == 'run':
        output = run_split(root, args.split)
    elif args.command == 'close':
        output = close_matrix(root)
    else:
        from collections import Counter
        meta = verify_inputs(root)
        rows = completed_results(root, meta)
        output = {'completed_attempts': len(rows), 'statuses': dict(Counter(r['status'] for r in rows)),
                  'planned': len(meta['jobs'])}
    print(json.dumps(output, indent=2))
