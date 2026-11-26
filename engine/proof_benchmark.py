"""BSD Lab v0.3 experiment: bounded, local model comparison.
No raw model-generated Lean text is executed. Models select sequences of trusted tactics.
Benchmark results are separate from the public research ledger.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import urllib.request
import uuid

from verification import sha256_text, verify_task_candidate

ROOT = Path(__file__).resolve().parent.parent
API = 'http://127.0.0.1:11434'
MODELS = ['qwen2.5-coder:7b', 'qwen2-math:7b-instruct']
# Shared vocabulary, not a per-theorem list of answers. All code is developer-authored.
TACTICS = [
    'rfl', 'simp', 'simp_all', 'ring', 'ring_nf', 'norm_num',
    'exact h', 'rw [h]', 'rw [← h]', 'simpa only [neg_sq] using h',
    'linarith', 'nlinarith', 'linear_combination u^6 * h',
    'exact mul_ne_zero (pow_ne_zero 12 hu) hd',
    'exact WeierstrassCurve.b_relation W', 'decide', 'assumption',
]
FROZEN_BENCHMARK_HASHES = {
    ('BENCH-01', 1): 'e19a5ec3ff4af5ea0e11e53b84d807f8e47475ef5c90f97edd1ddb8793c86d08',
    ('BENCH-02', 1): 'f1d7869467848a4ab990657e427e51ba6a20b2564ba0de8ab4535b28e129c8e8',
    ('BENCH-03', 1): 'b26cc8fe488f13188f135e6cd7cc8346efd5ec87712532c11b64ba26e1515b8f',
    ('BENCH-04', 1): 'b61acab7d208dfe5f2844302aa432acb1c62bbf70e52511db969e1c123b38a88',
    ('BENCH-05', 1): '3f0417af765bd24c08b241e672e166e456e174c5adc65df41c01cba460cb1cef',
    ('BENCH-06', 1): 'f650d195dfcb55eb6c8e967d323e6c4ac7b715a4ad5a868b00f169cc0bf63bcd',
}


def benchmark_task(task_id, name, suffix, version=1):
    statement = 'theorem ' + name + ' ' + suffix
    digest = sha256_text(statement)
    if FROZEN_BENCHMARK_HASHES.get((task_id, version)) != digest:
        raise ValueError(f'Benchmark statement changed for {task_id} version {version}.')
    return {
        'id': task_id,
        'version': version,
        'name': name,
        'statement': statement,
        'statement_sha256': digest,
        'imports': ('Mathlib',),
    }


TASKS = [
    benchmark_task('BENCH-01', 'bench_symmetry',
        '(a b x y : ℚ) (h : y^2 = x^3 + a*x + b) :\n    (-y)^2 = x^3 + a*x + b'),
    benchmark_task('BENCH-02', 'bench_discriminant',
        '(a b u : ℚ) :\n    -16 * (4*(u^4*a)^3 + 27*(u^6*b)^2) = u^12 * (-16*(4*a^3+27*b^2))'),
    benchmark_task('BENCH-03', 'bench_scale',
        '(a b x y u : ℚ) (h : y^2 = x^3 + a*x + b) :\n    (u^3*y)^2 = (u^2*x)^3 + (u^4*a)*(u^2*x) + u^6*b'),
    benchmark_task('BENCH-04', 'bench_secant',
        '(a x z : ℚ) :\n    (x^3 + a*x) - (z^3 + a*z) = (x-z)*(x^2+x*z+z^2+a)'),
    benchmark_task('BENCH-05', 'bench_nonzero',
        '(u d : ℚ) (hu : u ≠ 0) (hd : d ≠ 0) :\n    u^12 * d ≠ 0'),
    benchmark_task('BENCH-06', 'bench_b_relation',
        '(W : WeierstrassCurve ℚ) :\n    4*W.b₈ = W.b₂*W.b₆ - W.b₄^2'),
]


def request(endpoint, payload=None, timeout=300):
    req = urllib.request.Request(API + endpoint,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def propose(model, statement, history):
    schema = {'type': 'object', 'properties': {'steps': {
        'type': 'array', 'items': {'type': 'integer', 'enum': list(range(1, len(TACTICS)+1))},
        'minItems': 1, 'maxItems': 3}}, 'required': ['steps'], 'additionalProperties': False}
    menu = '\n'.join(f'{i}: {t}' for i,t in enumerate(TACTICS,1))
    prompt = (f'Prove this fixed Lean 4 theorem with Mathlib:\n{statement}\n'
              f'Choose an ordered sequence of one to three tactics from this menu:\n{menu}\n'
              'Use only applicable tactics and stop once the goal is solved. '
              'Do not repeat a previous sequence. Return JSON with steps as integer IDs, '
              'for example {"steps":[1]}.\nPrevious attempts and feedback:\n'
              + json.dumps(history, ensure_ascii=False)[-2400:])
    result = request('/api/chat', {'model': model, 'stream': False, 'format': schema,
        'options': {'num_ctx': 4096, 'num_predict': 160, 'temperature': 0.2, 'seed': 42},
        'messages': [{'role':'system','content':'You are a Lean 4 proof search agent. Return only the requested structured response.'},
                     {'role':'user','content':prompt}]})
    raw = result['message']['content'].strip()
    try:
        data = json.loads(raw)
        steps = data['steps']
        if (not isinstance(data, dict) or set(data) != {'steps'} or not isinstance(steps, list)
                or not 1 <= len(steps) <= 3 or any(type(x) is not int or not 1 <= x <= len(TACTICS) for x in steps)):
            raise ValueError('invalid tactic IDs')
    except (ValueError, TypeError, KeyError):
        return None, raw, 'invalid_response'
    if any(h['steps'] == steps for h in history):
        return steps, raw, 'duplicate'
    return steps, raw, 'valid'


def verify(task, steps, path):
    assert all(type(x) is int and 1 <= x <= len(TACTICS) for x in steps)
    proof_steps = [TACTICS[index - 1] for index in steps]
    return verify_task_candidate(
        ROOT, task, proof_steps, path.relative_to(ROOT), timeout_seconds=180
    )


def write_report(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', nargs='+', choices=MODELS, default=MODELS)
    parser.add_argument('--tasks', type=int, choices=range(1,len(TASKS)+1), default=4)
    parser.add_argument('--attempts', type=int, choices=(1,2,3), default=3)
    args = parser.parse_args()
    models = list(dict.fromkeys(args.models))
    installed = request('/api/tags', timeout=15).get('models', [])
    names = {m.get('name') for m in installed} | {m.get('model') for m in installed}
    missing = set(models) - names
    if missing:
        raise SystemExit('Missing local model(s): ' + ', '.join(sorted(missing)))
    folder = ROOT / '.bsd-lab' / 'benchmarks' / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:6])
    folder.mkdir(parents=True)
    report = folder / 'report.json'
    data = {'classification':'known-result benchmark, not new BSD research', 'models': models,
            'attempt_limit':args.attempts, 'task_count':args.tasks, 'vocabulary':TACTICS, 'results':[], 'summaries':[]}
    write_report(report, data)
    print('BSD LAB v0.3 | sequential model benchmark', flush=True)
    print('Local report:', report.relative_to(ROOT), flush=True)
    try:
        for mi, model in enumerate(models):
            print('\nMODEL:', model, flush=True)
            model_start = time.monotonic()
            solved = 0
            for task in TASKS[:args.tasks]:
                task_id = task['id']
                statement = task['statement']
                history = []
                task_start = time.monotonic()
                outcome = 'unsolved_within_budget'
                for attempt in range(1,args.attempts+1):
                    print(f'[{task_id}] Attempt {attempt}: asking model', flush=True)
                    start = time.monotonic()
                    try:
                        steps, raw, status = propose(model, statement, history)
                    except (OSError, ValueError, KeyError) as exc:
                        steps, raw, status = None, '', 'model_error'
                        logs = f'{type(exc).__name__}: {exc}'
                    else:
                        logs = status
                    filename = None
                    verification = None
                    if status == 'valid':
                        path = folder / f'm{mi}_{task_id}_{attempt}.lean'
                        filename = path.name
                        print(f'[{task_id}] Tactics: ' + ' | '.join(TACTICS[x-1] for x in steps), flush=True)
                        verification = verify(task, steps, path)
                        status, logs = verification.status, verification.output
                    record = {'attempt': attempt, 'steps': steps, 'status':status, 'output':logs, 'raw_response':raw,
                              'file':filename, 'seconds':round(time.monotonic()-start,2),
                              'task_version':task['version'], 'statement_sha256':task['statement_sha256']}
                    if verification is not None:
                        record.update({
                            'source_sha256': verification.source_sha256,
                            'lean_returncode': verification.returncode,
                            'axioms': list(verification.axioms),
                            'axiom_audit': verification.axiom_audit,
                            'verification_seconds': verification.verification_seconds,
                            'verifier_version': verification.event_fields()['verifier_version'],
                        })
                    history.append(record)
                    data['results'].append(dict(record, model=model, task=task_id, statement=statement))
                    write_report(report,data)
                    print(f'[{task_id}] {status.upper()}', flush=True)
                    if status == 'passed':
                        solved += 1
                        outcome = 'passed'
                        break
                    if status == 'model_error':
                        outcome = 'model_error'
                        break
                print(f'[{task_id}] {outcome} ({time.monotonic()-task_start:.1f}s)', flush=True)
            records = [r for r in data['results'] if r['model']==model]
            summary = {'model':model, 'solved':solved, 'tasks':args.tasks, 'attempts':len(records),
                       'lean_runs':sum(r['file'] is not None for r in records),
                       'model_errors':sum(r['status']=='model_error' for r in records),
                       'seconds':round(time.monotonic()-model_start,2)}
            data['summaries'].append(summary)
            write_report(report,data)
            print('MODEL SUMMARY:', json.dumps(summary), flush=True)
    except KeyboardInterrupt:
        print('\nStopped by user; completed attempts remain saved.', flush=True)
    finally:
        print('\nBENCHMARK SUMMARY', flush=True)
        for s in data['summaries']:
            print(f"{s['model']}: {s['solved']}/{s['tasks']} tasks passed | {s['attempts']} attempts | {s['seconds']} seconds", flush=True)
        print('Report:', report.relative_to(ROOT), flush=True)
        print('Public research.json unchanged.', flush=True)


if __name__ == '__main__':
    main()
