"""BSD Lab v0.2 — bounded concurrent benchmark runner (macOS/Linux).
Run from your BSDLAB project: python3 engine/parallel_engine.py --workers 1 --tasks 4
Only trusted statements and tactics from task_library.py are executed.
Do not run the older orchestrator/verifier concurrently with this program.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time
import urllib.request
import uuid

from task_library import TASKS, event_matches_task
from verification import verify_task_candidate

ROOT = Path(__file__).resolve().parent.parent
MODEL = 'qwen2.5-coder:7b'
API = 'http://127.0.0.1:11434/api/chat'
PRINT_LOCK = threading.Lock()


def log(message):
    with PRINT_LOCK:
        print(message, flush=True)


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical(event):
    return json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


class Store:
    """Serialize short database writes and atomic website exports across workers."""
    def __init__(self, root):
        self.local = root / '.bsd-lab'
        self.local.mkdir(exist_ok=True)
        self.db = self.local / 'research.sqlite3'
        self.output = root / 'docs' / 'research.json'
        self.output.parent.mkdir(exist_ok=True)
        self.lock = threading.Lock()
        with sqlite3.connect(self.db) as conn:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, digest TEXT UNIQUE NOT NULL, payload TEXT NOT NULL)')
            # Merge previous JSON records (including older prototype runs) without duplicates.
            if self.output.exists() and self.output.stat().st_size:
                data = json.loads(self.output.read_text(encoding='utf-8'))
                if not isinstance(data.get('events'), list) or not all(isinstance(e, dict) for e in data['events']):
                    raise ValueError('Existing research.json has an unexpected format; no export performed.')
                for event in data['events']:
                    self.insert(conn, event)
        self.export()

    @staticmethod
    def insert(conn, event):
        payload = canonical(event)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        conn.execute('INSERT OR IGNORE INTO events(digest,payload) VALUES (?,?)', (digest, payload))

    def history(self):
        with sqlite3.connect(self.db) as conn:
            return [json.loads(row[0]) for row in conn.execute('SELECT payload FROM events ORDER BY seq')]

    def export(self):
        tmp = self.output.with_suffix('.tmp')
        tmp.write_text(json.dumps({'events': self.history()}, indent=2, ensure_ascii=False), encoding='utf-8')
        tmp.replace(self.output)

    def add(self, **event):
        event.update(timestamp=now(), classification='demonstration', model=MODEL)
        with self.lock:
            with sqlite3.connect(self.db) as conn:
                self.insert(conn, event)
            self.export()


def ask(role, prompt, limit=80, schema=None):
    instructions = (ROOT / 'agents' / (role + '.md')).read_text(encoding='utf-8')
    payload = {'model': MODEL, 'stream': False,
               'options': {'temperature': 0.2, 'num_predict': limit, 'num_ctx': 4096, 'repeat_penalty': 1.2},
               'messages': [{'role': 'system', 'content': instructions}, {'role': 'user', 'content': prompt}]}
    if schema is not None:
        payload['format'] = schema
    req = urllib.request.Request(API, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=300) as response:
        data = json.load(response)
    return data['message']['content'].strip(), data.get('done_reason')


def choose(role, prompt, options, label):
    if len(options) == 1:
        log(f'[{label}] Only one eligible option; scheduler selects it.')
        return 0, 'scheduler_single_option'
    schema = {'type': 'object', 'properties': {'choice': {'type': 'integer', 'enum': list(range(1, len(options)+1))}}, 'required': ['choice'], 'additionalProperties': False}
    menu = '\n'.join(f'{i+1}. {value}' for i, value in enumerate(options))
    for _ in range(2):
        log(f'[{label}] Asking model...')
        text, _ = ask(role, prompt + '\n' + menu + '\nReturn JSON with one integer choice. Schema: ' + json.dumps(schema), limit=64, schema=schema)
        try:
            number = json.loads(text)['choice']
            if type(number) is int and 1 <= number <= len(options):
                return number - 1, 'ai'
        except (ValueError, KeyError, TypeError):
            pass
        log(f'[{label}] Invalid structured response; retrying.')
    log(f'[{label}] Model could not choose; scheduler uses first eligible option.')
    return 0, 'scheduler_fallback'


def eligible(history):
    available = []
    for task in TASKS:
        relevant = [event for event in history if event_matches_task(event, task)]
        done = any(
            event.get('agent') in ('Prover', 'AI proof agent') and event.get('status') == 'passed'
            for event in relevant
        )
        failed = {event.get('tactic') for event in relevant if event.get('status') == 'failed'}
        if not done and any(tactic not in failed for tactic in task['tactics']):
            available.append(task)
    return available


def verify(task, tactic, attempt, run_id):
    # The model supplies only an integer. Code comes exclusively from the trusted local task library.
    assert tactic in task['tactics']
    relative = f"BSDLab/{task['name']}_{attempt}_{run_id}.lean"
    return verify_task_candidate(ROOT, task, [tactic], relative, timeout_seconds=180)


def run_task(store, task, worker, run_id):
    label = f'PROVER {worker} / {task["id"]}'
    previous = [
        event for event in store.history()
        if event_matches_task(event, task) and event.get('agent') in ('Prover', 'AI proof agent')
    ]
    failed = {e.get('tactic') for e in previous if e.get('status') == 'failed'}
    remaining = [t for t in task['tactics'] if t not in failed]
    attempt = max((e.get('attempt', 0) for e in previous if isinstance(e.get('attempt', 0), int)), default=0)
    feedback = previous[-1].get('output', '')[-1500:] if previous else 'No prior attempts.'
    status = 'not_attempted'
    log(f'[{label}] Task started: {task["name"]}')
    while remaining:
        selected, source = choose('prover', f"Prove the fixed theorem:\n{task['statement']}\nPrevious Lean feedback:\n{feedback}\nSelect an approved tactic:", remaining, label)
        tactic = remaining.pop(selected)
        attempt += 1
        log(f'[{label}] Attempt {attempt}: {tactic}')
        verification = verify(task, tactic, attempt, run_id)
        status = verification.public_status
        logs = verification.output
        # Preserve old agent field for the website; expose worker and selection provenance separately.
        event = dict(
            agent='Prover', worker=worker, task=task['id'], task_version=task['version'],
            program=task.get('program'), statement=task['statement'], tactic=tactic,
            attempt=attempt, selection_source=source, run_id=run_id,
        )
        event.update(verification.event_fields())
        store.add(**event)
        log(f'[{label}] LEAN {status.upper()}')
        feedback = logs[-1500:]
        if status == 'passed':
            break
    # Critic is advisory only; no ability to accept or execute proof code.
    log(f'[CRITIC {worker} / {task["id"]}] Reviewing...')
    try:
        critique, reason = ask('critic', f"Fixed theorem:\n{task['statement']}\nFinal Lean status: {status}.\nExplain what the theorem says and its limitations. Do not claim novelty or BSD progress. Use two short complete sentences.", limit=256)
        store.add(agent='Critic', worker=worker, task=task['id'], task_version=task['version'], statement_sha256=task['statement_sha256'], status='reviewed', assessment=critique, assessment_truncated=(reason == 'length'), run_id=run_id)
    except Exception as exc:
        log(f'[CRITIC {worker}] Review unavailable: {type(exc).__name__}')
        store.add(agent='Critic', worker=worker, task=task['id'], task_version=task['version'], statement_sha256=task['statement_sha256'], status='review_error', assessment='AI review unavailable; Lean result is unchanged.', run_id=run_id)
    return task['id'], status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workers', type=int, choices=(1, 2), default=1)
    parser.add_argument('--tasks', type=int, choices=range(1, len(TASKS) + 1), default=4, metavar=f'1-{len(TASKS)}')
    args = parser.parse_args()
    local = ROOT / '.bsd-lab'
    local.mkdir(exist_ok=True)
    with (local / 'runner.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Another parallel engine is already running.')
        store = Store(ROOT)
        available = eligible(store.history())
        log(f'BSD LAB v0.2 | {args.workers} workers | {len(available)} eligible tasks')
        if not available:
            log('No eligible benchmark tasks remain. Existing history preserved.')
            return
        # Check server before scheduling.
        with urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=15) as response:
            models = json.load(response).get('models', [])
        if not any(m.get('name') == MODEL or m.get('model') == MODEL for m in models):
            raise SystemExit(f'Local model missing: {MODEL}')
        run_id = uuid.uuid4().hex[:10]
        count = min(args.tasks, len(available))
        results = []
        started = time.monotonic()
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            # Select distinct tasks in each batch; one worker per task.
            for offset in range(0, count, args.workers):
                futures = {}
                for worker in range(1, min(args.workers, count-offset)+1):
                    choice, source = choose('director', 'Choose an eligible benchmark task.', [f"{t['id']} {t['name']}" for t in available], 'DIRECTOR')
                    task = available.pop(choice)
                    log(f'[DIRECTOR] {task["id"]} -> Prover {worker} ({source})')
                    futures[pool.submit(run_task, store, task, worker, run_id)] = task
                for future in as_completed(futures):
                    task = futures[future]
                    try:
                        results.append(future.result())
                    except Exception as exc:
                        log(f'[{task["id"]}] Worker stopped: {type(exc).__name__}: {exc}')
                        results.append((task['id'], 'worker_error'))
        log('\nRESEARCH CYCLE FINISHED')
        for task_id, status in results:
            log(f'{task_id}: {status}')
        log(f'Elapsed: {time.monotonic()-started:.1f} seconds. Records saved to docs/research.json.')


if __name__ == '__main__':
    main()
