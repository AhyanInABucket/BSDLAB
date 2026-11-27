"""Authoritative Phase 3 research persistence for BSD Lab.

The store accepts only structured records from trusted engine code. It does not
execute model output or alter mathematical statements.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import uuid

from verification import VERIFIER_VERSION


ROOT = Path(__file__).resolve().parent.parent
SCHEMA_VERSION = 1
MIGRATION_NAME = '0001_normalized_research'
MIGRATION_PATH = ROOT / 'engine' / 'migrations' / f'{MIGRATION_NAME}.sql'
ORIGINAL_HISTORICAL_EVENT_COUNT = 42
ORIGINAL_HISTORICAL_SEQUENCE_SHA256 = (
    '213e76cd1a7aaf8aead6d5c80de1daaf3705bc8f365801ce2a6de81b7136a39c'
)
WRITER_TIMEOUT_SECONDS = 5.0
MAX_PUBLIC_DIAGNOSTIC_CHARS = 12000

_PROCESS_LOCK = threading.Lock()
_HELD_WRITER_LOCKS = set()


class ResearchStoreError(RuntimeError):
    pass


class MigrationError(ResearchStoreError):
    pass


class WriterBusyError(ResearchStoreError):
    pass


class ImmutableRecordError(ResearchStoreError):
    pass


@dataclass(frozen=True)
class MigrationReport:
    applied: bool
    schema_version: int
    legacy_event_count: int
    legacy_sequence_sha256: str
    task_count: int
    task_version_count: int
    run_count: int
    attempt_count: int
    review_count: int
    artifact_count: int
    retrieval_query_count: int
    foreign_key_violations: int
    integrity_check: str


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def canonical_json(payload):
    return json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def sha256_bytes(content):
    return hashlib.sha256(content).hexdigest()


def sha256_text(content):
    return sha256_bytes(content.encode('utf-8'))


def new_identifier(kind):
    if not re.fullmatch(r'[a-z][a-z0-9_]*', kind):
        raise ValueError('identifier kind must be lowercase ASCII')
    return f'{kind}_{uuid.uuid4().hex}'


def stable_legacy_identifier(kind, *parts):
    payload = '\0'.join(str(part) for part in parts)
    return f'{kind}_legacy_{sha256_text(payload)[:24]}'


def environment_fingerprint(root=ROOT):
    root = Path(root)
    files = ('lean-toolchain', 'lake-manifest.json', 'lakefile.toml', 'engine/verification.py')
    payload = {
        'schema_version': 1,
        'files': {
            name: sha256_bytes((root / name).read_bytes())
            for name in files
        },
    }
    return sha256_text(canonical_json(payload))


def _table_exists(connection, name):
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _iter_sql_statements(source):
    buffer = ''
    for line in source.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            buffer = ''
            if statement:
                yield statement
    if buffer.strip():
        raise MigrationError('migration SQL ended with an incomplete statement')


def historical_integrity(connection):
    if not _table_exists(connection, 'legacy_events'):
        return {'count': 0, 'sequence_sha256': sha256_bytes(b''), 'valid': True}
    rows = connection.execute(
        'SELECT seq, digest, payload FROM legacy_events ORDER BY seq'
    ).fetchall()
    expected_sequence = list(range(1, len(rows) + 1))
    actual_sequence = [row[0] for row in rows]
    payloads_valid = all(sha256_text(row[2]) == row[1] for row in rows)
    sequence_digest = sha256_text(''.join(row[2] + '\n' for row in rows))
    return {
        'count': len(rows),
        'sequence_sha256': sequence_digest,
        'valid': actual_sequence == expected_sequence and payloads_valid,
    }


def _empty_configuration():
    payload = canonical_json({})
    return payload, sha256_text(payload)


def _run_configuration(events):
    worker_values = [event.get('worker') for event in events if isinstance(event.get('worker'), int)]
    payload = canonical_json({'historical_import': True})
    return payload, sha256_text(payload), max(worker_values, default=1)


def _insert_catalog_tasks(connection, task_catalog, applied_at):
    for task in task_catalog:
        connection.execute(
            """
            INSERT INTO mathematical_tasks(
              task_id, title, task_kind, program, created_at, metadata_origin
            ) VALUES (?, ?, 'demonstration', ?, ?, 'trusted_catalog')
            """,
            (task['id'], task.get('name'), task.get('program'), applied_at),
        )
        connection.execute(
            """
            INSERT INTO task_versions(
              task_id, version, statement, statement_sha256, declaration_name,
              imports_json, environment_fingerprint, created_at, metadata_origin
            ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, 'trusted_catalog')
            """,
            (
                task['id'],
                task['version'],
                task['statement'],
                task['statement_sha256'],
                task.get('name'),
                canonical_json(list(task.get('imports', ()))),
                applied_at,
            ),
        )


def _legacy_run_id(event, fallback_run_id):
    original = event.get('run_id')
    return original if isinstance(original, str) and original else fallback_run_id


def _insert_legacy_runs(connection, events, applied_at, fallback_run_id):
    grouped = {}
    for event in events:
        run_id = _legacy_run_id(event, fallback_run_id)
        grouped.setdefault(run_id, []).append(event)
    empty_model_config, empty_model_hash = _empty_configuration()
    for run_id, run_events in sorted(grouped.items()):
        timestamps = sorted(
            event['timestamp'] for event in run_events
            if isinstance(event.get('timestamp'), str) and event['timestamp']
        )
        run_config, run_config_hash, workers = _run_configuration(run_events)
        original_run_id = run_id != fallback_run_id
        model_names = sorted({
            event['model'] for event in run_events
            if isinstance(event.get('model'), str) and event['model']
        })
        connection.execute(
            """
            INSERT INTO research_runs(
              run_id, run_kind, research_classification, status, started_at, finished_at,
              worker_count, environment_fingerprint, model_name, model_digest,
              model_configuration_json, model_configuration_sha256,
              run_configuration_json, run_configuration_sha256, external_run_id,
              identity_origin, metadata_origin, inferred_fields_json
            ) VALUES (?, 'demonstration', 'historical_demonstration', 'completed', ?, ?, ?,
                      NULL, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                timestamps[0] if timestamps else applied_at,
                timestamps[-1] if timestamps else applied_at,
                workers,
                model_names[0] if len(model_names) == 1 else None,
                empty_model_config,
                empty_model_hash,
                run_config,
                run_config_hash,
                run_id if original_run_id else None,
                'original' if original_run_id else 'migration_assigned',
                'mixed' if original_run_id else 'inferred',
                canonical_json([] if original_run_id else ['run_id']),
            ),
        )


def _legacy_attempt_status(event):
    if event.get('status') == 'passed':
        return 'legacy_passed_unrevalidated', 'passed', None
    return 'legacy_failed_unclassified', 'failed', 'unknown'


def _insert_legacy_records(connection, task_catalog, applied_at, fail_after=None):
    rows = connection.execute(
        'SELECT seq, digest, payload FROM legacy_events ORDER BY seq'
    ).fetchall()
    events = [json.loads(row[2]) for row in rows]
    fallback_run_id = stable_legacy_identifier('run', 'unscoped', *(row[1] for row in rows))
    _insert_catalog_tasks(connection, task_catalog, applied_at)
    _insert_legacy_runs(connection, events, applied_at, fallback_run_id)
    tasks = {(task['id'], task['version']): task for task in task_catalog}
    current_tasks = {task['id']: task for task in task_catalog}
    latest_attempt = {}
    imported = 0
    for (seq, digest, payload), event in zip(rows, events):
        agent = event.get('agent')
        run_id = _legacy_run_id(event, fallback_run_id)
        task = current_tasks.get(event.get('task'))
        task_id = task['id'] if task else None
        task_version = task['version'] if task else None
        inferred = []
        if not event.get('run_id'):
            inferred.append('run_id')
        if task is not None:
            if event.get('task_version') is None:
                inferred.append('task_version')
            if event.get('statement_sha256') is None:
                inferred.append('statement_sha256')
        if agent in ('Prover', 'AI proof agent', 'Manual demonstration'):
            attempt_id = stable_legacy_identifier('attempt', seq, digest)
            previous_attempt_id = latest_attempt.get((run_id, task_id))
            if previous_attempt_id is not None:
                inferred.append('previous_attempt_id')
            normalized_status, public_status, failure_class = _legacy_attempt_status(event)
            inferred.extend(['attempt_id', 'normalized_status'])
            action = {'tactic': event['tactic']} if isinstance(event.get('tactic'), str) else {}
            model_config, model_config_hash = _empty_configuration()
            connection.execute(
                """
                INSERT INTO proof_attempts(
                  attempt_id, run_id, task_id, task_version, attempt_number,
                  previous_attempt_id, normalized_status, public_status, failure_class,
                  selection_source, action_schema, action_schema_version, action_json,
                  statement_sha256, proof_source_sha256, environment_fingerprint,
                  model_name, model_digest, model_configuration_json,
                  model_configuration_sha256,
                  verification_status, verifier_version, lean_returncode, axioms_json,
                  axiom_audit, verification_seconds, budget_json, diagnostic_text,
                  diagnostic_public, created_at, legacy_event_seq, metadata_origin,
                  inferred_fields_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'legacy_tactic', 1, ?, ?, NULL,
                          NULL, ?, NULL, ?, ?, 'legacy_unrevalidated', NULL, NULL, '[]', NULL,
                          ?, '{}', ?, ?, ?, ?, 'mixed', ?)
                """,
                (
                    attempt_id,
                    run_id,
                    task_id,
                    task_version,
                    event.get('attempt') if isinstance(event.get('attempt'), int) else None,
                    previous_attempt_id,
                    normalized_status,
                    public_status,
                    failure_class,
                    event.get('selection_source'),
                    canonical_json(action),
                    task['statement_sha256'] if task else None,
                    event.get('model'),
                    model_config,
                    model_config_hash,
                    event.get('verification_seconds')
                    if isinstance(event.get('verification_seconds'), (int, float)) else None,
                    event.get('output'),
                    event.get('output'),
                    event.get('timestamp') if isinstance(event.get('timestamp'), str) else applied_at,
                    seq,
                    canonical_json(sorted(set(inferred))),
                ),
            )
            if task_id is not None:
                latest_attempt[(run_id, task_id)] = attempt_id
            normalized_kind = 'attempt'
            normalized_id = attempt_id
        elif agent == 'Critic':
            review_id = stable_legacy_identifier('review', seq, digest)
            attempt_id = latest_attempt.get((run_id, task_id))
            inferred.extend(['review_id'])
            if attempt_id is not None:
                inferred.append('attempt_id')
            connection.execute(
                """
                INSERT INTO mathematical_reviews(
                  review_id, run_id, attempt_id, task_id, task_version, reviewer_kind,
                  reviewer_name, model_name, status, assessment, advisory_only,
                  created_at, legacy_event_seq, metadata_origin, inferred_fields_json
                ) VALUES (?, ?, ?, ?, ?, 'ai', 'Critic', ?, ?, ?, 1, ?, ?, 'mixed', ?)
                """,
                (
                    review_id,
                    run_id,
                    attempt_id,
                    task_id,
                    task_version,
                    event.get('model'),
                    event.get('status', 'reviewed'),
                    event.get('assessment', ''),
                    event.get('timestamp') if isinstance(event.get('timestamp'), str) else applied_at,
                    seq,
                    canonical_json(sorted(set(inferred))),
                ),
            )
            normalized_kind = 'review'
            normalized_id = review_id
        else:
            normalized_kind = 'unclassified'
            normalized_id = None
        connection.execute(
            """
            INSERT INTO legacy_event_metadata(
              legacy_event_seq, normalized_kind, normalized_id, metadata_origin,
              inferred_fields_json, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                seq,
                normalized_kind,
                normalized_id,
                'mixed' if inferred else 'original',
                canonical_json(sorted(set(inferred))),
                applied_at,
            ),
        )
        imported += 1
        if fail_after is not None and imported >= fail_after:
            raise MigrationError('injected migration failure')
    if len(tasks) != len(task_catalog):
        raise MigrationError('task catalog contains duplicate identities')


def _migration_report(connection, applied):
    legacy = historical_integrity(connection)
    counts = {}
    for name in (
        'mathematical_tasks', 'task_versions', 'research_runs', 'proof_attempts',
        'mathematical_reviews', 'proof_artifacts', 'retrieval_queries',
    ):
        counts[name] = connection.execute(f'SELECT count(*) FROM {name}').fetchone()[0]
    foreign_keys = connection.execute('PRAGMA foreign_key_check').fetchall()
    integrity = connection.execute('PRAGMA integrity_check').fetchone()[0]
    return MigrationReport(
        applied=applied,
        schema_version=connection.execute('PRAGMA user_version').fetchone()[0],
        legacy_event_count=legacy['count'],
        legacy_sequence_sha256=legacy['sequence_sha256'],
        task_count=counts['mathematical_tasks'],
        task_version_count=counts['task_versions'],
        run_count=counts['research_runs'],
        attempt_count=counts['proof_attempts'],
        review_count=counts['mathematical_reviews'],
        artifact_count=counts['proof_artifacts'],
        retrieval_query_count=counts['retrieval_queries'],
        foreign_key_violations=len(foreign_keys),
        integrity_check=integrity,
    )


def migrate_database(database_path, task_catalog, fail_after_legacy_events=None):
    database_path = Path(database_path)
    migration_source = MIGRATION_PATH.read_text(encoding='utf-8')
    migration_hash = sha256_text(migration_source)
    connection = sqlite3.connect(database_path, timeout=WRITER_TIMEOUT_SECONDS)
    connection.execute('PRAGMA foreign_keys = ON')
    try:
        version = connection.execute('PRAGMA user_version').fetchone()[0]
        if version == SCHEMA_VERSION:
            row = connection.execute(
                'SELECT source_sha256 FROM schema_migrations WHERE version = ?',
                (SCHEMA_VERSION,),
            ).fetchone()
            if row is None or row[0] != migration_hash:
                raise MigrationError('schema version exists with unexpected migration identity')
            report = _migration_report(connection, applied=False)
            if report.foreign_key_violations or report.integrity_check != 'ok':
                raise MigrationError('existing normalized database failed integrity checks')
            return report
        if version != 0:
            raise MigrationError(f'unsupported database schema version: {version}')
        connection.execute('BEGIN IMMEDIATE')
        try:
            has_events = _table_exists(connection, 'events')
            has_legacy = _table_exists(connection, 'legacy_events')
            if has_events and has_legacy:
                raise MigrationError('database contains both events and legacy_events')
            if has_events:
                columns = connection.execute('PRAGMA table_info(events)').fetchall()
                if [column[1] for column in columns] != ['seq', 'digest', 'payload']:
                    raise MigrationError('legacy events table has an unexpected schema')
                connection.execute('ALTER TABLE events RENAME TO legacy_events')
            for statement in _iter_sql_statements(migration_source):
                connection.execute(statement)
            legacy = historical_integrity(connection)
            if not legacy['valid']:
                raise MigrationError('legacy event sequence or payload digest is invalid')
            applied_at = utc_now()
            _insert_legacy_records(
                connection,
                task_catalog,
                applied_at,
                fail_after=fail_after_legacy_events,
            )
            connection.execute(
                """
                INSERT INTO schema_migrations(
                  version, name, source_sha256, applied_at,
                  historical_event_count, historical_sequence_sha256
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    SCHEMA_VERSION,
                    MIGRATION_NAME,
                    migration_hash,
                    applied_at,
                    legacy['count'],
                    legacy['sequence_sha256'],
                ),
            )
            metadata = {
                'schema_version': str(SCHEMA_VERSION),
                'legacy_event_count': str(legacy['count']),
                'legacy_sequence_sha256': legacy['sequence_sha256'],
                'writer_policy': 'single-authoritative-writer',
            }
            connection.executemany(
                'INSERT INTO database_metadata(key, value) VALUES (?, ?)',
                sorted(metadata.items()),
            )
            connection.execute(f'PRAGMA user_version = {SCHEMA_VERSION}')
            if connection.execute('PRAGMA foreign_key_check').fetchall():
                raise MigrationError('foreign-key check failed during migration')
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        report = _migration_report(connection, applied=True)
        if report.integrity_check != 'ok' or report.foreign_key_violations:
            raise MigrationError('migrated database failed final integrity checks')
        return report
    finally:
        connection.close()


def backup_database(source_path, destination_path):
    source_path = Path(source_path)
    destination_path = Path(destination_path)
    if destination_path.exists():
        raise FileExistsError(destination_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(f'{source_path.resolve().as_uri()}?mode=ro', uri=True)
    destination = sqlite3.connect(destination_path)
    try:
        source.backup(destination)
        if destination.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise MigrationError('SQLite backup failed integrity check')
    finally:
        destination.close()
        source.close()


def atomic_write_text(path, text, replace=os.replace):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    try:
        with temporary.open('x', encoding='utf-8') as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except Exception:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise


def _normalize_verification_status(status):
    mapping = {
        'passed': 'verified',
        'lean_error': 'lean_error',
        'timeout': 'timeout',
        'runner_error': 'runner_error',
        'source_rejected': 'source_rejected',
        'audit_missing': 'audit_missing',
        'audit_ambiguous': 'audit_ambiguous',
        'unauthorized_axioms': 'unauthorized_axioms',
        'invalid_response': 'invalid_response',
        'forbidden_action': 'forbidden_action',
        'missing_declaration': 'missing_declaration',
        'elaboration_mismatch': 'elaboration_mismatch',
        'unsolved_goals': 'unsolved_goals',
        'resource_exhaustion': 'resource_exhaustion',
        'infrastructure_error': 'infrastructure_error',
    }
    return mapping.get(status, 'infrastructure_error')


def _failure_class(status):
    mapping = {
        'lean_error': 'unsolved_goals',
        'timeout': 'timeout',
        'runner_error': 'infrastructure_error',
        'source_rejected': 'forbidden_action',
        'audit_missing': 'audit_rejection',
        'audit_ambiguous': 'audit_rejection',
        'unauthorized_axioms': 'audit_rejection',
        'invalid_response': 'invalid_response',
        'forbidden_action': 'forbidden_action',
        'missing_declaration': 'missing_declaration',
        'elaboration_mismatch': 'elaboration_mismatch',
        'unsolved_goals': 'unsolved_goals',
        'resource_exhaustion': 'resource_exhaustion',
        'infrastructure_error': 'infrastructure_error',
    }
    return mapping.get(status)


class ResearchStore:
    def __init__(self, root=ROOT, database_path=None, export_path=None, auto_export=True):
        supplied_root = Path(root)
        self.root = supplied_root.resolve()
        self._redaction_paths = tuple(dict.fromkeys(
            (str(supplied_root), str(self.root), str(Path.home()), str(Path.home().resolve()))
        ))
        self.database_path = Path(database_path or self.root / '.bsd-lab' / 'research.sqlite3')
        self.export_path = Path(export_path or self.root / 'docs' / 'research.json')
        self.auto_export = auto_export
        self._thread_lock = threading.RLock()
        self._closed = False
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_path = self.database_path.with_suffix(self.database_path.suffix + '.writer.lock')
        self._lock_handle = self._lock_path.open('a')
        lock_key = str(self._lock_path.resolve())
        with _PROCESS_LOCK:
            if lock_key in _HELD_WRITER_LOCKS:
                self._lock_handle.close()
                raise WriterBusyError('another research writer is active in this process')
            _HELD_WRITER_LOCKS.add(lock_key)
        self._lock_key = lock_key
        try:
            try:
                fcntl.flock(self._lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise WriterBusyError('another research writer holds the database lock') from error
            self.connection = sqlite3.connect(
                self.database_path,
                timeout=WRITER_TIMEOUT_SECONDS,
                isolation_level=None,
                check_same_thread=False,
            )
            self.connection.row_factory = sqlite3.Row
            self.connection.execute('PRAGMA foreign_keys = ON')
            self.connection.execute('PRAGMA busy_timeout = 5000')
            version = self.connection.execute('PRAGMA user_version').fetchone()[0]
            if version != SCHEMA_VERSION:
                raise ResearchStoreError(
                    f'research database schema is {version}; rehearse and approve migration first'
                )
            self.connection.execute('PRAGMA journal_mode = WAL')
            if self.connection.execute('PRAGMA foreign_key_check').fetchall():
                raise ResearchStoreError('research database has foreign-key violations')
        except Exception:
            self._release_lock()
            raise

    def _release_lock(self):
        if hasattr(self, 'connection'):
            try:
                self.connection.close()
            except sqlite3.Error:
                pass
            del self.connection
        if hasattr(self, '_lock_handle') and not self._lock_handle.closed:
            try:
                fcntl.flock(self._lock_handle, fcntl.LOCK_UN)
            finally:
                self._lock_handle.close()
        if hasattr(self, '_lock_key'):
            with _PROCESS_LOCK:
                _HELD_WRITER_LOCKS.discard(self._lock_key)

    def close(self):
        if self._closed:
            return
        self._closed = True
        if hasattr(self, 'connection'):
            try:
                self.connection.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            except sqlite3.Error:
                pass
        self._release_lock()

    def __enter__(self):
        return self

    def __exit__(self, exception_type, exception, traceback):
        self.close()

    @contextmanager
    def transaction(self):
        with self._thread_lock:
            self.connection.execute('BEGIN IMMEDIATE')
            try:
                yield self.connection
                self.connection.commit()
            except Exception:
                self.connection.rollback()
                raise

    def create_run(
        self,
        run_kind,
        research_classification,
        model_name=None,
        model_digest=None,
        model_configuration=None,
        run_configuration=None,
        worker_count=1,
        run_id=None,
        environment=None,
        started_at=None,
    ):
        run_id = run_id or new_identifier('run')
        model_json = canonical_json(model_configuration or {})
        run_json = canonical_json(run_configuration or {})
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO research_runs(
                  run_id, run_kind, research_classification, status, started_at, finished_at,
                  worker_count, environment_fingerprint, model_name, model_digest,
                  model_configuration_json, model_configuration_sha256,
                  run_configuration_json, run_configuration_sha256, external_run_id,
                  identity_origin, metadata_origin, inferred_fields_json
                ) VALUES (?, ?, ?, 'active', ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, NULL,
                          'generated', 'original', '[]')
                """,
                (
                    run_id,
                    run_kind,
                    research_classification,
                    started_at or utc_now(),
                    worker_count,
                    environment or environment_fingerprint(self.root),
                    model_name,
                    model_digest,
                    model_json,
                    sha256_text(model_json),
                    run_json,
                    sha256_text(run_json),
                ),
            )
        return run_id

    def finish_run(self, run_id, status='completed', finished_at=None):
        if status not in {'completed', 'failed', 'interrupted'}:
            raise ValueError('invalid terminal run status')
        with self.transaction() as connection:
            cursor = connection.execute(
                "UPDATE research_runs SET status = ?, finished_at = ? "
                "WHERE run_id = ? AND status = 'active'",
                (status, finished_at or utc_now(), run_id),
            )
            if cursor.rowcount != 1:
                raise ImmutableRecordError('run is missing or already terminal')
        if self.auto_export:
            self.export_public_snapshot()

    def register_task_version(self, task, task_kind='demonstration'):
        statement_hash = sha256_text(task['statement'])
        if statement_hash != task['statement_sha256']:
            raise ResearchStoreError('task statement hash mismatch')
        imports_json = canonical_json(list(task.get('imports', ())))
        with self.transaction() as connection:
            parent = connection.execute(
                """
                SELECT title, task_kind, program FROM mathematical_tasks
                WHERE task_id = ?
                """,
                (task['id'],),
            ).fetchone()
            expected_parent = (task.get('name'), task_kind, task.get('program'))
            if parent is not None and tuple(parent) != expected_parent:
                raise ImmutableRecordError('task identity already exists with other metadata')
            existing = connection.execute(
                """
                SELECT statement, statement_sha256, declaration_name, imports_json
                FROM task_versions WHERE task_id = ? AND version = ?
                """,
                (task['id'], task['version']),
            ).fetchone()
            expected = (
                task['statement'], task['statement_sha256'], task.get('name'), imports_json
            )
            if existing is not None:
                if tuple(existing) != expected:
                    raise ImmutableRecordError('task version identity already exists with other data')
                return
            connection.execute(
                """
                INSERT OR IGNORE INTO mathematical_tasks(
                  task_id, title, task_kind, program, created_at, metadata_origin
                ) VALUES (?, ?, ?, ?, ?, 'trusted_catalog')
                """,
                (task['id'], task.get('name'), task_kind, task.get('program'), utc_now()),
            )
            connection.execute(
                """
                INSERT INTO task_versions(
                  task_id, version, statement, statement_sha256, declaration_name,
                  imports_json, environment_fingerprint, created_at, metadata_origin
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'trusted_catalog')
                """,
                (
                    task['id'], task['version'], task['statement'], task['statement_sha256'],
                    task.get('name'), imports_json, environment_fingerprint(self.root), utc_now(),
                ),
            )

    def history(self):
        with self._thread_lock:
            legacy = [
                json.loads(row[0])
                for row in self.connection.execute(
                    'SELECT payload FROM legacy_events ORDER BY seq'
                )
            ]
            current = [
                json.loads(row[0])
                for row in self.connection.execute(
                    'SELECT public_payload_json FROM research_events ORDER BY event_seq'
                )
            ]
            return legacy + current

    def _run_environment(self, connection, run_id):
        row = connection.execute(
            'SELECT status, environment_fingerprint FROM research_runs WHERE run_id = ?',
            (run_id,),
        ).fetchone()
        if row is None:
            raise ResearchStoreError('unknown research run')
        if row['status'] != 'active':
            raise ImmutableRecordError('cannot add evidence to a terminal run')
        return row['environment_fingerprint']

    def _next_event_sequence(self, connection):
        legacy_max = connection.execute(
            'SELECT coalesce(max(seq), 0) FROM legacy_events'
        ).fetchone()[0]
        current_max = connection.execute(
            'SELECT coalesce(max(event_seq), 0) FROM research_events'
        ).fetchone()[0]
        return max(legacy_max, current_max) + 1

    def _artifact_source(self, verification):
        if verification.source_sha256 is None:
            return None
        relative = Path(verification.file)
        if relative.is_absolute() or relative.suffix != '.lean':
            raise ResearchStoreError('proof artifact path must be a relative Lean file')
        path = (self.root / relative).resolve()
        try:
            path.relative_to(self.root)
        except ValueError as error:
            raise ResearchStoreError('proof artifact path escaped project root') from error
        source = path.read_text(encoding='utf-8')
        if sha256_text(source) != verification.source_sha256:
            raise ResearchStoreError('proof artifact source hash mismatch')
        return relative.as_posix(), source

    def _sanitize_public_text(self, text):
        if text is None:
            return None
        sanitized = str(text)
        for path in self._redaction_paths[:2]:
            sanitized = sanitized.replace(path, '<project>')
        for path in self._redaction_paths[2:]:
            sanitized = sanitized.replace(path, '<home>')
        return sanitized[:MAX_PUBLIC_DIAGNOSTIC_CHARS]

    def record_attempt(
        self,
        run_id,
        task,
        attempt_number,
        selection_source,
        action,
        verification,
        model_name=None,
        model_digest=None,
        model_configuration=None,
        budget=None,
        previous_attempt_id=None,
        retrieval_queries=(),
        dependencies=(),
        attempt_id=None,
        created_at=None,
        agent='Prover',
        worker=None,
        research_classification='demonstration',
    ):
        attempt_id = attempt_id or new_identifier('attempt')
        created_at = created_at or utc_now()
        artifact_source = self._artifact_source(verification)
        public_diagnostic = self._sanitize_public_text(verification.output)
        action_schema_version = (action or {}).get('schema_version', 1)
        if type(action_schema_version) is not int or action_schema_version < 1:
            raise ResearchStoreError('action schema version must be a positive integer')
        action_json = canonical_json(action or {})
        model_json = canonical_json(model_configuration or {})
        budget_json = canonical_json(budget or {})
        normalized_status = _normalize_verification_status(verification.status)
        artifact_id = None
        with self.transaction() as connection:
            environment = self._run_environment(connection, run_id)
            task_id = task['id'] if task else None
            task_version = task['version'] if task else None
            statement_hash = task['statement_sha256'] if task else verification.statement_sha256
            if task is not None:
                row = connection.execute(
                    """
                    SELECT statement_sha256 FROM task_versions
                    WHERE task_id = ? AND version = ?
                    """,
                    (task_id, task_version),
                ).fetchone()
                if row is None or row[0] != statement_hash:
                    raise ResearchStoreError('attempt task version is not registered exactly')
            connection.execute(
                """
                INSERT INTO proof_attempts(
                  attempt_id, run_id, task_id, task_version, attempt_number,
                  previous_attempt_id, normalized_status, public_status, failure_class,
                  selection_source, action_schema, action_schema_version, action_json,
                  statement_sha256, proof_source_sha256, environment_fingerprint,
                  model_name, model_digest, model_configuration_json,
                  model_configuration_sha256, verification_status, verifier_version,
                  lean_returncode, axioms_json,
                  axiom_audit, verification_seconds, budget_json, diagnostic_text,
                  diagnostic_public, created_at, legacy_event_seq, metadata_origin,
                  inferred_fields_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'trusted_template_action', ?, ?, ?, ?,
                          ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 'original', '[]')
                """,
                (
                    attempt_id,
                    run_id,
                    task_id,
                    task_version,
                    attempt_number,
                    previous_attempt_id,
                    normalized_status,
                    verification.public_status,
                    _failure_class(verification.status),
                    selection_source,
                    action_schema_version,
                    action_json,
                    statement_hash,
                    verification.source_sha256,
                    environment,
                    model_name,
                    model_digest,
                    model_json,
                    sha256_text(model_json),
                    verification.status,
                    VERIFIER_VERSION,
                    verification.returncode,
                    canonical_json(list(verification.axioms)),
                    verification.axiom_audit,
                    verification.verification_seconds,
                    budget_json,
                    verification.output,
                    public_diagnostic,
                    created_at,
                ),
            )
            if artifact_source is not None:
                relative_path, source = artifact_source
                artifact_id = stable_legacy_identifier(
                    'artifact', attempt_id, verification.source_sha256
                )
                connection.execute(
                    """
                    INSERT INTO proof_artifacts(
                      artifact_id, attempt_id, relative_path, declaration_name, source_text,
                      source_sha256, statement_sha256, verification_status, axiom_audit,
                      axioms_json, environment_fingerprint, created_at, metadata_origin
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'generated')
                    """,
                    (
                        artifact_id,
                        attempt_id,
                        relative_path,
                        verification.declaration,
                        source,
                        verification.source_sha256,
                        statement_hash,
                        verification.status,
                        verification.axiom_audit,
                        canonical_json(list(verification.axioms)),
                        environment,
                        created_at,
                    ),
                )
                dependency_rows = [
                    {'dependency_kind': 'axiom', 'declaration_name': axiom}
                    for axiom in verification.axioms
                ] + list(dependencies)
                for order, dependency in enumerate(dependency_rows, start=1):
                    connection.execute(
                        """
                        INSERT INTO proof_dependencies(
                          artifact_id, dependency_order, dependency_kind, declaration_name,
                          declaration_id, dependency_artifact_id, catalog_fingerprint,
                          signature_sha256
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            artifact_id,
                            order,
                            dependency['dependency_kind'],
                            dependency.get('declaration_name'),
                            dependency.get('declaration_id'),
                            dependency.get('dependency_artifact_id'),
                            dependency.get('catalog_fingerprint'),
                            dependency.get('signature_sha256'),
                        ),
                    )
            for query_record in retrieval_queries:
                retrieval_id = query_record.get('retrieval_id') or new_identifier('retrieval')
                query_text = query_record['query']
                results = list(query_record.get('results', ()))
                connection.execute(
                    """
                    INSERT INTO retrieval_queries(
                      retrieval_id, attempt_id, catalog_profile, catalog_fingerprint,
                      query_text, retrieval_mode, result_limit, query_sha256, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        retrieval_id,
                        attempt_id,
                        query_record['catalog_profile'],
                        query_record['catalog_fingerprint'],
                        query_text,
                        query_record['mode'],
                        query_record.get('result_limit', len(results) or 10),
                        sha256_text(query_text),
                        created_at,
                    ),
                )
                for result in results:
                    connection.execute(
                        """
                        INSERT INTO retrieval_results(
                          retrieval_id, rank, declaration_id, declaration_name,
                          declaration_kind, module_name, signature_sha256, score
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            retrieval_id,
                            result['rank'],
                            result['declaration_id'],
                            result['name'],
                            result.get('kind'),
                            result.get('module'),
                            result.get('signature_sha256'),
                            result.get('score'),
                        ),
                    )
            event = {
                'agent': agent,
                'attempt_id': attempt_id,
                'run_id': run_id,
                'timestamp': created_at,
                'classification': research_classification,
                'status': verification.public_status,
                'verification_status': verification.status,
                'attempt': attempt_number,
                'selection_source': selection_source,
                'action': action or {},
                'file': verification.file,
                'declaration': verification.declaration,
                'statement_sha256': statement_hash,
                'source_sha256': verification.source_sha256,
                'lean_returncode': verification.returncode,
                'axioms': list(verification.axioms),
                'axiom_audit': verification.axiom_audit,
                'verification_seconds': verification.verification_seconds,
                'output': public_diagnostic,
                'model': model_name,
            }
            if task is not None:
                event.update(
                    task=task_id,
                    task_version=task_version,
                    statement=task['statement'],
                    program=task.get('program'),
                )
            if worker is not None:
                event['worker'] = worker
            if isinstance(action, dict) and isinstance(action.get('tactic'), str):
                event['tactic'] = action['tactic']
            payload = canonical_json(event)
            connection.execute(
                """
                INSERT INTO research_events(
                  event_seq, event_id, event_kind, run_id, attempt_id, review_id,
                  created_at, public_payload_json, public_payload_sha256
                ) VALUES (?, ?, 'attempt', ?, ?, NULL, ?, ?, ?)
                """,
                (
                    self._next_event_sequence(connection),
                    new_identifier('event'),
                    run_id,
                    attempt_id,
                    created_at,
                    payload,
                    sha256_text(payload),
                ),
            )
        if self.auto_export:
            self.export_public_snapshot()
        return attempt_id, artifact_id

    def record_review(
        self,
        run_id,
        assessment,
        status='reviewed',
        attempt_id=None,
        task=None,
        reviewer_kind='ai',
        reviewer_name='Critic',
        model_name=None,
        review_id=None,
        created_at=None,
        research_classification='demonstration',
    ):
        review_id = review_id or new_identifier('review')
        created_at = created_at or utc_now()
        public_assessment = self._sanitize_public_text(assessment) or ''
        with self.transaction() as connection:
            self._run_environment(connection, run_id)
            task_id = task['id'] if task else None
            task_version = task['version'] if task else None
            if attempt_id is not None:
                attempt = connection.execute(
                    'SELECT run_id FROM proof_attempts WHERE attempt_id = ?',
                    (attempt_id,),
                ).fetchone()
                if attempt is None or attempt['run_id'] != run_id:
                    raise ResearchStoreError('review attempt does not belong to the run')
            connection.execute(
                """
                INSERT INTO mathematical_reviews(
                  review_id, run_id, attempt_id, task_id, task_version, reviewer_kind,
                  reviewer_name, model_name, status, assessment, advisory_only,
                  created_at, legacy_event_seq, metadata_origin, inferred_fields_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, NULL, 'original', '[]')
                """,
                (
                    review_id,
                    run_id,
                    attempt_id,
                    task_id,
                    task_version,
                    reviewer_kind,
                    reviewer_name,
                    model_name,
                    status,
                    assessment,
                    created_at,
                ),
            )
            event = {
                'agent': reviewer_name,
                'review_id': review_id,
                'run_id': run_id,
                'attempt_id': attempt_id,
                'timestamp': created_at,
                'classification': research_classification,
                'status': status,
                'assessment': public_assessment,
                'model': model_name,
                'advisory_only': True,
            }
            if task is not None:
                event.update(
                    task=task_id,
                    task_version=task_version,
                    statement_sha256=task['statement_sha256'],
                )
            payload = canonical_json(event)
            connection.execute(
                """
                INSERT INTO research_events(
                  event_seq, event_id, event_kind, run_id, attempt_id, review_id,
                  created_at, public_payload_json, public_payload_sha256
                ) VALUES (?, ?, 'review', ?, NULL, ?, ?, ?, ?)
                """,
                (
                    self._next_event_sequence(connection),
                    new_identifier('event'),
                    run_id,
                    review_id,
                    created_at,
                    payload,
                    sha256_text(payload),
                ),
            )
        if self.auto_export:
            self.export_public_snapshot()
        return review_id

    def _public_rows(self, query, parameters=()):
        return [dict(row) for row in self.connection.execute(query, parameters)]

    def public_snapshot(self):
        with self._thread_lock:
            return self._public_snapshot_unlocked()

    def _public_snapshot_unlocked(self):
        legacy = historical_integrity(self.connection)
        runs = self._public_rows(
            """
            SELECT run_id, run_kind, research_classification, status, started_at, finished_at,
                   worker_count, environment_fingerprint, model_name, model_digest,
                   model_configuration_sha256, run_configuration_sha256,
                   identity_origin, metadata_origin
            FROM research_runs ORDER BY started_at, run_id
            """
        )
        tasks = self._public_rows(
            """
            SELECT t.task_id, t.title, t.task_kind, t.program, t.metadata_origin,
                   v.version, v.statement, v.statement_sha256, v.declaration_name,
                   v.imports_json, v.environment_fingerprint
            FROM mathematical_tasks AS t
            JOIN task_versions AS v ON v.task_id = t.task_id
            ORDER BY t.task_id, v.version
            """
        )
        for task in tasks:
            task['imports'] = json.loads(task.pop('imports_json'))
        attempts = self._public_rows(
            """
            SELECT attempt_id, run_id, task_id, task_version, attempt_number,
                   previous_attempt_id, normalized_status, public_status, failure_class,
                   selection_source, action_schema, action_schema_version, action_json,
                   statement_sha256, proof_source_sha256, environment_fingerprint,
                   model_name, model_digest, model_configuration_sha256,
                   verification_status, verifier_version,
                   lean_returncode, axioms_json, axiom_audit, verification_seconds,
                   budget_json, diagnostic_public, created_at, legacy_event_seq,
                   metadata_origin, inferred_fields_json
            FROM proof_attempts ORDER BY created_at, attempt_id
            """
        )
        for attempt in attempts:
            attempt['action'] = json.loads(attempt.pop('action_json'))
            attempt['axioms'] = json.loads(attempt.pop('axioms_json'))
            attempt['budget'] = json.loads(attempt.pop('budget_json'))
            attempt['inferred_fields'] = json.loads(attempt.pop('inferred_fields_json'))
            artifact_rows = self._public_rows(
                """
                SELECT artifact_id, relative_path, declaration_name, source_text,
                       source_sha256, statement_sha256, verification_status,
                       axiom_audit, axioms_json, environment_fingerprint, created_at,
                       metadata_origin
                FROM proof_artifacts WHERE attempt_id = ? ORDER BY artifact_id
                """,
                (attempt['attempt_id'],),
            )
            for artifact in artifact_rows:
                artifact['axioms'] = json.loads(artifact.pop('axioms_json'))
                artifact['dependencies'] = self._public_rows(
                    """
                    SELECT dependency_order, dependency_kind, declaration_name,
                           declaration_id, dependency_artifact_id, catalog_fingerprint,
                           signature_sha256
                    FROM proof_dependencies WHERE artifact_id = ? ORDER BY dependency_order
                    """,
                    (artifact['artifact_id'],),
                )
            attempt['artifacts'] = artifact_rows
            retrievals = self._public_rows(
                """
                SELECT retrieval_id, catalog_profile, catalog_fingerprint, query_text,
                       retrieval_mode, result_limit, query_sha256, created_at
                FROM retrieval_queries WHERE attempt_id = ? ORDER BY created_at, retrieval_id
                """,
                (attempt['attempt_id'],),
            )
            for retrieval in retrievals:
                retrieval['results'] = self._public_rows(
                    """
                    SELECT rank, declaration_id, declaration_name, declaration_kind,
                           module_name, signature_sha256, score
                    FROM retrieval_results WHERE retrieval_id = ? ORDER BY rank
                    """,
                    (retrieval['retrieval_id'],),
                )
            attempt['retrieval'] = retrievals
        reviews = self._public_rows(
            """
            SELECT review_id, run_id, attempt_id, task_id, task_version, reviewer_kind,
                   reviewer_name, model_name, status, assessment, advisory_only,
                   created_at, legacy_event_seq, metadata_origin, inferred_fields_json
            FROM mathematical_reviews ORDER BY created_at, review_id
            """
        )
        for review in reviews:
            review['advisory_only'] = bool(review['advisory_only'])
            review['inferred_fields'] = json.loads(review.pop('inferred_fields_json'))
        return {
            'schema_version': SCHEMA_VERSION,
            'snapshot': {
                'generated_at': utc_now(),
                'historical_event_count': legacy['count'],
                'historical_sequence_sha256': legacy['sequence_sha256'],
                'event_count': len(self.history()),
            },
            'events': self.history(),
            'research': {
                'runs': runs,
                'task_versions': tasks,
                'attempts': attempts,
                'reviews': reviews,
            },
        }

    def export_public_snapshot(self, path=None, replace=os.replace):
        destination = Path(path or self.export_path)
        rendered = json.dumps(
            self.public_snapshot(), indent=2, sort_keys=True, ensure_ascii=False
        ) + '\n'
        atomic_write_text(destination, rendered, replace=replace)
        return destination

    def table_counts(self):
        names = (
            'legacy_events', 'research_runs', 'mathematical_tasks', 'task_versions',
            'proof_attempts', 'mathematical_reviews', 'proof_artifacts',
            'proof_dependencies', 'retrieval_queries', 'retrieval_results',
            'research_events',
        )
        with self._thread_lock:
            return {
                name: self.connection.execute(f'SELECT count(*) FROM {name}').fetchone()[0]
                for name in names
            }


def report_as_dict(report):
    return asdict(report)
