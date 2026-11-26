from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'engine'))

from research_store import (
    MigrationError,
    ResearchStore,
    ResearchStoreError,
    WriterBusyError,
    canonical_json,
    historical_integrity,
    migrate_database,
    sha256_text,
)


@dataclass(frozen=True)
class FakeVerification:
    status: str
    output: str
    file: str = 'BSDLab/candidate.lean'
    declaration: str = 'candidate'
    source_sha256: str | None = None
    statement_sha256: str | None = None
    returncode: int | None = 1
    axioms: tuple[str, ...] = ()
    axiom_audit: str = 'missing'
    verification_seconds: float = 0.1

    @property
    def public_status(self):
        return 'passed' if self.status == 'passed' else 'failed'


def task(version=1, statement=None):
    statement = statement or 'theorem phase3_example : True'
    return {
        'id': 'PHASE3-TEST',
        'version': version,
        'name': 'phase3_example',
        'statement': statement,
        'statement_sha256': sha256_text(statement),
        'imports': ('Mathlib',),
        'program': 'Phase 3 tests',
    }


def create_legacy_database(path, events):
    connection = sqlite3.connect(path)
    connection.execute(
        'CREATE TABLE events ('
        'seq INTEGER PRIMARY KEY, digest TEXT UNIQUE NOT NULL, payload TEXT NOT NULL)'
    )
    for event in events:
        payload = canonical_json(event)
        connection.execute(
            'INSERT INTO events(digest, payload) VALUES (?, ?)',
            (hashlib.sha256(payload.encode()).hexdigest(), payload),
        )
    connection.commit()
    connection.close()


class ResearchStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / 'engine').mkdir()
        (self.root / 'BSDLab').mkdir()
        (self.root / 'lean-toolchain').write_text('leanprover/lean4:test\n', encoding='utf-8')
        (self.root / 'lake-manifest.json').write_text('{}\n', encoding='utf-8')
        (self.root / 'lakefile.toml').write_text('name = "test"\n', encoding='utf-8')
        (self.root / 'engine' / 'verification.py').write_text(
            "VERIFIER_VERSION = 'test'\n", encoding='utf-8'
        )
        self.database = self.root / 'research.sqlite3'
        self.export = self.root / 'research.json'
        self.catalog = [task()]

    def tearDown(self):
        self.temporary.cleanup()

    def migrate_empty(self):
        migrate_database(self.database, self.catalog)

    def open_store(self, auto_export=False):
        return ResearchStore(
            self.root,
            database_path=self.database,
            export_path=self.export,
            auto_export=auto_export,
        )

    def test_historical_migration_preserves_payloads_and_is_idempotent(self):
        events = [
            {
                'agent': 'Prover',
                'task': 'PHASE3-TEST',
                'attempt': 1,
                'status': 'failed',
                'tactic': 'simp',
                'classification': 'demonstration',
                'timestamp': '2026-01-01T00:00:00+00:00',
            },
            {
                'agent': 'Critic',
                'task': 'PHASE3-TEST',
                'status': 'reviewed',
                'assessment': 'Advisory only.',
                'classification': 'demonstration',
                'timestamp': '2026-01-01T00:00:01+00:00',
            },
        ]
        create_legacy_database(self.database, events)
        expected_digest = sha256_text(''.join(canonical_json(event) + '\n' for event in events))
        first = migrate_database(self.database, self.catalog)
        second = migrate_database(self.database, self.catalog)
        self.assertTrue(first.applied)
        self.assertFalse(second.applied)
        self.assertEqual(2, first.legacy_event_count)
        self.assertEqual(expected_digest, first.legacy_sequence_sha256)
        self.assertEqual(1, first.attempt_count)
        self.assertEqual(1, first.review_count)
        with self.open_store() as store:
            self.assertEqual(events, store.history())
            metadata = store.connection.execute(
                'SELECT metadata_origin, inferred_fields_json FROM proof_attempts'
            ).fetchone()
            self.assertEqual('mixed', metadata[0])
            self.assertIn('task_version', json.loads(metadata[1]))

    def test_migration_failure_rolls_back_schema_and_data(self):
        events = [
            {'agent': 'Prover', 'status': 'failed', 'timestamp': f'2026-01-01T00:00:0{i}+00:00'}
            for i in range(2)
        ]
        create_legacy_database(self.database, events)
        with self.assertRaisesRegex(MigrationError, 'injected'):
            migrate_database(self.database, self.catalog, fail_after_legacy_events=1)
        connection = sqlite3.connect(self.database)
        try:
            self.assertEqual(0, connection.execute('PRAGMA user_version').fetchone()[0])
            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            self.assertIn('events', tables)
            self.assertNotIn('legacy_events', tables)
            self.assertEqual(2, connection.execute('SELECT count(*) FROM events').fetchone()[0])
        finally:
            connection.close()

    def test_legacy_schema_is_refused_until_migrated(self):
        create_legacy_database(self.database, [])
        with self.assertRaisesRegex(ResearchStoreError, 'rehearse and approve migration'):
            self.open_store()

    def test_duplicate_attempt_identity_and_updates_are_rejected(self):
        self.migrate_empty()
        verification = FakeVerification('timeout', 'timeout', returncode=None)
        with self.open_store() as store:
            run_id = store.create_run('demonstration', 'demonstration')
            attempt_id = 'attempt_' + '1' * 32
            store.record_attempt(
                run_id, self.catalog[0], 1, 'deterministic', {'tactic': 'simp'},
                verification, attempt_id=attempt_id,
            )
            with self.assertRaises(sqlite3.IntegrityError):
                store.record_attempt(
                    run_id, self.catalog[0], 2, 'deterministic', {'tactic': 'simp'},
                    verification, attempt_id=attempt_id,
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'immutable'):
                store.connection.execute(
                    "UPDATE proof_attempts SET public_status = 'passed' WHERE attempt_id = ?",
                    (attempt_id,),
                )

    def test_task_versions_are_separate_and_statement_hashes_are_enforced(self):
        self.migrate_empty()
        second = task(2, 'theorem phase3_example : 1 = 1')
        with self.open_store() as store:
            store.register_task_version(second)
            versions = store.connection.execute(
                'SELECT version, statement_sha256 FROM task_versions ORDER BY version'
            ).fetchall()
            self.assertEqual([1, 2], [row[0] for row in versions])
            changed = dict(second, statement='theorem phase3_example : False')
            with self.assertRaisesRegex(ResearchStoreError, 'statement hash mismatch'):
                store.register_task_version(changed)

    def test_failed_and_timeout_attempts_are_retained(self):
        self.migrate_empty()
        with self.open_store() as store:
            run_id = store.create_run('demonstration', 'demonstration')
            first, _ = store.record_attempt(
                run_id, self.catalog[0], 1, 'deterministic', {'tactic': 'simp'},
                FakeVerification('lean_error', 'unsolved goals'),
            )
            store.record_attempt(
                run_id, self.catalog[0], 2, 'deterministic', {'tactic': 'ring'},
                FakeVerification('timeout', 'timed out', returncode=None),
                previous_attempt_id=first,
            )
            rows = store.connection.execute(
                'SELECT normalized_status, failure_class FROM proof_attempts ORDER BY attempt_number'
            ).fetchall()
            self.assertEqual(
                [('lean_error', 'unsolved_goals'), ('timeout', 'timeout')],
                [tuple(row) for row in rows],
            )

    def test_structured_plan_failures_keep_exact_classifications(self):
        self.migrate_empty()
        with self.open_store() as store:
            run_id = store.create_run('benchmark', 'known_result_benchmark')
            for number, status in enumerate(
                ('invalid_response', 'forbidden_action', 'infrastructure_error'),
                start=1,
            ):
                store.record_attempt(
                    run_id,
                    self.catalog[0],
                    number,
                    'ai_no_retrieval',
                    {'schema': 'bsd-proof-plan', 'validation_code': status},
                    FakeVerification(status, status, returncode=None),
                )
            rows = store.connection.execute(
                'SELECT normalized_status, failure_class '
                'FROM proof_attempts ORDER BY attempt_number'
            ).fetchall()
            self.assertEqual(
                [
                    ('invalid_response', 'invalid_response'),
                    ('forbidden_action', 'forbidden_action'),
                    ('infrastructure_error', 'infrastructure_error'),
                ],
                [tuple(row) for row in rows],
            )

    def test_single_writer_lock_and_shared_thread_serialization(self):
        self.migrate_empty()
        with self.open_store(auto_export=True) as store:
            with self.assertRaises(WriterBusyError):
                self.open_store()
            run_id = store.create_run('demonstration', 'demonstration')
            errors = []
            barrier = threading.Barrier(3)

            def write_attempt(number):
                try:
                    barrier.wait()
                    store.record_attempt(
                        run_id, self.catalog[0], number, 'deterministic',
                        {'tactic': f'tactic-{number}'},
                        FakeVerification('lean_error', f'failure-{number}'),
                    )
                except Exception as error:
                    errors.append(error)

            threads = [threading.Thread(target=write_attempt, args=(number,)) for number in (1, 2)]
            for thread in threads:
                thread.start()
            barrier.wait()
            for thread in threads:
                thread.join()
            self.assertEqual([], errors)
            self.assertEqual(2, store.table_counts()['proof_attempts'])
        exported = json.loads(self.export.read_text(encoding='utf-8'))
        self.assertEqual(2, len(exported['research']['attempts']))
        self.assertEqual(2, len(exported['events']))

    def test_foreign_keys_and_failed_transaction_recovery(self):
        self.migrate_empty()
        duplicate_results = [
            {
                'rank': 1,
                'declaration_id': 'decl_' + character * 64,
                'name': f'Declaration.{character}',
                'kind': 'theorem',
                'module': 'Mathlib.Test',
                'signature_sha256': character * 64,
                'score': 1,
            }
            for character in ('a', 'b')
        ]
        with self.open_store() as store:
            run_id = store.create_run('demonstration', 'demonstration')
            with self.assertRaises(sqlite3.IntegrityError):
                store.record_attempt(
                    run_id, self.catalog[0], 1, 'deterministic', {'tactic': 'simp'},
                    FakeVerification('lean_error', 'failure'),
                    retrieval_queries=[{
                        'catalog_profile': 'pilot-upstream',
                        'catalog_fingerprint': 'c' * 64,
                        'query': 'test query',
                        'mode': 'name',
                        'results': duplicate_results,
                    }],
                )
            self.assertEqual(0, store.table_counts()['proof_attempts'])
            self.assertEqual(0, store.table_counts()['retrieval_queries'])
            self.assertEqual([], store.connection.execute('PRAGMA foreign_key_check').fetchall())

    def test_retrieval_provenance_is_stored_without_executing_it(self):
        self.migrate_empty()
        result = {
            'rank': 1,
            'declaration_id': 'decl_' + 'd' * 64,
            'name': 'WeierstrassCurve.localPolynomial',
            'kind': 'definition',
            'module': 'Mathlib.EllipticCurve',
            'signature_sha256': 'e' * 64,
            'score': 42,
        }
        with self.open_store() as store:
            run_id = store.create_run('demonstration', 'demonstration')
            store.record_attempt(
                run_id, self.catalog[0], 1, 'deterministic', {'tactic': 'simp'},
                FakeVerification('lean_error', 'failure'),
                retrieval_queries=[{
                    'catalog_profile': 'pilot-upstream',
                    'catalog_fingerprint': 'f' * 64,
                    'query': 'local polynomial',
                    'mode': 'name',
                    'result_limit': 10,
                    'results': [result],
                }],
            )
            query = store.connection.execute(
                'SELECT catalog_fingerprint, retrieval_mode FROM retrieval_queries'
            ).fetchone()
            ranked = store.connection.execute(
                'SELECT rank, declaration_id FROM retrieval_results'
            ).fetchone()
            self.assertEqual(('f' * 64, 'name'), tuple(query))
            self.assertEqual((1, result['declaration_id']), tuple(ranked))

    def test_verified_artifact_hash_and_dependencies_are_exported(self):
        self.migrate_empty()
        source = 'import Mathlib\n\ntheorem candidate : True := by trivial\n'
        proof = self.root / 'BSDLab' / 'candidate.lean'
        proof.write_text(source, encoding='utf-8')
        verification = FakeVerification(
            'passed',
            'verified',
            source_sha256=sha256_text(source),
            statement_sha256=self.catalog[0]['statement_sha256'],
            returncode=0,
            axioms=('Classical.choice',),
            axiom_audit='passed',
        )
        with self.open_store() as store:
            run_id = store.create_run('demonstration', 'demonstration')
            _, artifact_id = store.record_attempt(
                run_id, self.catalog[0], 1, 'deterministic', {'tactic': 'trivial'},
                verification,
            )
            snapshot = store.public_snapshot()
            artifact = snapshot['research']['attempts'][0]['artifacts'][0]
            self.assertEqual(artifact_id, artifact['artifact_id'])
            self.assertEqual(source, artifact['source_text'])
            self.assertEqual(sha256_text(source), artifact['source_sha256'])
            self.assertEqual('axiom', artifact['dependencies'][0]['dependency_kind'])

    def test_atomic_export_preserves_previous_file_on_replace_failure(self):
        self.migrate_empty()
        self.export.write_text('previous snapshot\n', encoding='utf-8')

        def fail_replace(source, destination):
            raise OSError('injected replace failure')

        with self.open_store() as store:
            with self.assertRaisesRegex(OSError, 'injected'):
                store.export_public_snapshot(replace=fail_replace)
        self.assertEqual('previous snapshot\n', self.export.read_text(encoding='utf-8'))
        self.assertEqual([], list(self.root.glob('.research.json.*.tmp')))

    def test_finishing_a_run_refreshes_the_atomic_export(self):
        self.migrate_empty()
        with self.open_store(auto_export=True) as store:
            run_id = store.create_run('benchmark', 'known_result_benchmark')
            store.finish_run(run_id, status='completed')
        exported = json.loads(self.export.read_text(encoding='utf-8'))
        self.assertEqual('completed', exported['research']['runs'][0]['status'])
        self.assertIsNotNone(exported['research']['runs'][0]['finished_at'])

    def test_public_export_is_website_compatible_and_redacts_private_paths(self):
        event = {
            'agent': 'Manual demonstration',
            'status': 'passed',
            'classification': 'demonstration',
            'timestamp': '2026-01-01T00:00:00+00:00',
        }
        create_legacy_database(self.database, [event])
        migrate_database(self.database, self.catalog)
        private_output = f'failure at {self.root}/secret.lean'
        with self.open_store(auto_export=True) as store:
            run_id = store.create_run('demonstration', 'demonstration')
            store.record_attempt(
                run_id, self.catalog[0], 1, 'deterministic', {'tactic': 'simp'},
                FakeVerification('lean_error', private_output),
            )
        exported = json.loads(self.export.read_text(encoding='utf-8'))
        self.assertEqual(1, exported['schema_version'])
        self.assertEqual(event, exported['events'][0])
        self.assertEqual(2, len(exported['events']))
        self.assertNotIn(str(self.root), self.export.read_text(encoding='utf-8'))
        self.assertIn('<project>', exported['events'][1]['output'])

    def test_all_production_writers_use_shared_store(self):
        for filename in ('parallel_engine.py', 'orchestrator.py', 'verifier.py'):
            source = (ROOT / 'engine' / filename).read_text(encoding='utf-8')
            self.assertIn('ResearchStore', source)
            self.assertNotIn('sqlite3.connect', source)
            self.assertNotIn('temporary.replace(OUTPUT)', source)
        verifier_source = (ROOT / 'engine' / 'verifier.py').read_text(encoding='utf-8')
        self.assertIn('verification.public_status.upper()', verifier_source)
        self.assertNotIn('event["status"]', verifier_source)


if __name__ == '__main__':
    unittest.main()
