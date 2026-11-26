"""Harmless integration probes for BSD Lab's macOS execution boundary."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import threading
import uuid

from execution_security import (
    SessionBudget,
    run_isolated_process,
    verify_isolation_available,
)
from verification import verify_existing_file


ROOT = Path(__file__).resolve().parent.parent


def _probe(command, allowed, timeout=5, memory=128):
    return run_isolated_process(
        command,
        cwd=allowed,
        read_paths=(command[0],),
        write_directory=allowed,
        timeout_seconds=timeout,
        memory_limit_mb=memory,
        environment={'PATH': '/usr/bin:/bin', 'HOME': str(allowed)},
    )


def run_selftest(root=ROOT):
    root = Path(root).resolve()
    label = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    output = root / '.bsd-lab' / 'security-selftest' / f'{label}-{uuid.uuid4().hex[:8]}'
    allowed = output / 'allowed'
    blocked = output / 'blocked'
    allowed.mkdir(parents=True)
    blocked.mkdir()
    secret = blocked / 'harmless-secret.txt'
    secret.write_text('developer-authored isolation fixture\n', encoding='utf-8')
    results = {}

    preflight = verify_isolation_available(allowed)
    results['seatbelt_preflight'] = preflight.returncode == 0 and preflight.isolation_applied

    readable = _probe(['/bin/cat', str(secret)], allowed)
    results['unapproved_read_denied'] = (
        readable.returncode != 0 and 'developer-authored isolation fixture' not in readable.output
    )

    outside_write = blocked / 'must-not-exist'
    denied_write = _probe(['/usr/bin/touch', str(outside_write)], allowed)
    results['unapproved_write_denied'] = denied_write.returncode != 0 and not outside_write.exists()

    inside_write = allowed / 'allowed-write'
    allowed_write = _probe(['/usr/bin/touch', str(inside_write)], allowed)
    results['approved_write_allowed'] = allowed_write.returncode == 0 and inside_write.is_file()

    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    listener.settimeout(2)
    accepted = []

    def accept_once():
        try:
            connection, _address = listener.accept()
            accepted.append(True)
            connection.close()
        except (OSError, socket.timeout):
            pass

    thread = threading.Thread(target=accept_once)
    thread.start()
    port = listener.getsockname()[1]
    network = _probe(['/usr/bin/nc', '-z', '127.0.0.1', str(port)], allowed)
    thread.join(timeout=3)
    listener.close()
    results['network_denied'] = network.returncode != 0 and not accepted

    timeout = _probe(['/bin/sleep', '5'], allowed, timeout=0.2)
    results['timeout_cleanup'] = (
        timeout.timed_out and timeout.cleanup_succeeded and timeout.returncode is not None
    )

    memory = _probe(['/bin/sleep', '5'], allowed, timeout=5, memory=0.001)
    results['memory_cleanup'] = memory.memory_exceeded and memory.cleanup_succeeded

    session = run_isolated_process(
        ['/bin/sleep', '5'],
        cwd=allowed,
        read_paths=('/bin/sleep',),
        write_directory=allowed,
        timeout_seconds=5,
        memory_limit_mb=128,
        session_budget=SessionBudget(0.2),
        environment={'PATH': '/usr/bin:/bin', 'HOME': str(allowed)},
    )
    results['session_budget_cleanup'] = session.session_exceeded and session.cleanup_succeeded

    lean_directory = allowed / 'lean'
    lean_directory.mkdir()
    lean_source = lean_directory / 'IsolationFixture.lean'
    lean_source.write_text(
        'import Mathlib\n\n'
        'axiom bsd_lab_custom_axiom : False\n\n'
        'theorem bsd_lab_isolation_fixture : True := by trivial\n\n'
        'theorem bsd_lab_unauthorized_fixture : False := bsd_lab_custom_axiom\n\n'
        '#print axioms bsd_lab_isolation_fixture\n'
        '#print axioms bsd_lab_unauthorized_fixture\n',
        encoding='utf-8',
    )
    lean = verify_existing_file(
        root,
        lean_source.relative_to(root),
        ('bsd_lab_isolation_fixture', 'bsd_lab_unauthorized_fixture'),
        timeout_seconds=120,
        require_isolation=True,
        experiment_directory=allowed,
        session_budget=SessionBudget(180),
    )
    results['lean_isolated'] = (
        lean.returncode == 0
        and lean.isolation_applied
        and lean.cleanup_succeeded
        and "'bsd_lab_isolation_fixture' does not depend on any axioms" in lean.output
    )
    results['unauthorized_axiom_rejected'] = (
        lean.status == 'unauthorized_axioms'
        and lean.axiom_audit == 'unauthorized_axioms'
        and 'bsd_lab_custom_axiom' in lean.axioms
    )
    report = {
        'schema_version': 1,
        'classification': 'developer-authored harmless execution-security fixtures',
        'created_at': datetime.now(timezone.utc).isoformat(),
        'results': results,
        'lean_peak_rss_mb': lean.peak_rss_mb,
        'lean_status': lean.status,
        'lean_returncode': lean.returncode,
        'lean_axiom_audit': lean.axiom_audit,
        'lean_axioms': list(lean.axioms),
        'lean_output_tail': lean.output[-2000:],
        'passed': all(results.values()),
    }
    report_path = output / 'report.json'
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return report_path, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    report_path, report = run_selftest()
    print(json.dumps(report, indent=2, sort_keys=True))
    print('Report:', report_path.relative_to(ROOT))
    raise SystemExit(0 if report['passed'] else 1)


if __name__ == '__main__':
    main()
