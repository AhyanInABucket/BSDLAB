from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest


ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from research_objectives import (
    CATALOG_FINGERPRINT,
    CATALOG_PROFILE,
    OBJECTIVES,
    PINNED_DECLARATIONS,
)
from research_store import ResearchStore, migrate_database, sha256_text
from supervised_engine import (
    MODEL_OPTIONS,
    SupervisedEngineError,
    plan_context,
    run_arm,
    run_experiment,
    validate_catalog,
)
from verification import VerificationResult


class FakeCatalog:
    profile = CATALOG_PROFILE
    fingerprint = CATALOG_FINGERPRINT

    def __init__(self, _profile=CATALOG_PROFILE):
        self.search_calls = []

    def __enter__(self):
        return self

    def __exit__(self, exception_type, exception, traceback):
        return None

    def declaration(self, name):
        premise = next(
            (item for item in PINNED_DECLARATIONS.values() if item.name == name),
            None,
        )
        if premise is None:
            return None
        return {
            'declaration_id': premise.declaration_id,
            'name': premise.name,
            'signature_sha256': premise.signature_sha256,
            'usable': True,
        }

    def search(self, query, limit=10, mode='name'):
        self.search_calls.append((query, limit, mode))
        premise = PINNED_DECLARATIONS['premise-b-relation']
        result = {
            'rank': 1,
            'score': 100,
            'declaration_id': premise.declaration_id,
            'name': premise.name,
            'kind': 'theorem',
            'is_instance': False,
            'module': 'Mathlib.AlgebraicGeometry.EllipticCurve.Weierstrass',
            'signature': '∀ (W : WeierstrassCurve ℚ), 4 * W.b₈ = W.b₂ * W.b₆ - W.b₄ ^ 2',
            'signature_sha256': premise.signature_sha256,
            'axioms': ['Quot.sound', 'propext'],
            'source': None,
        }
        return {
            'status': 'matches',
            'existence_conclusion': 'not_assessed',
            'query': query,
            'mode': mode,
            'profile': self.profile,
            'catalog_fingerprint': self.fingerprint,
            'results': [result],
        }


class FakeModelClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def installed_models(self, timeout_seconds=15):
        self.last_inventory_timeout_seconds = timeout_seconds
        return {
            'qwen2.5-coder:7b': {
                'name': 'qwen2.5-coder:7b',
                'digest': 'model-digest',
                'size': 1,
                'modified_at': '2026-01-01T00:00:00Z',
            }
        }

    def propose(self, model, prompt, schema, timeout_seconds=300):
        self.calls += 1
        self.last_prompt = prompt
        self.last_schema = schema
        self.last_timeout_seconds = timeout_seconds
        return self.responses.pop(0), {'seconds': 0.01, 'eval_count': 8}


class SupervisedEngineTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / 'engine' / 'retrieval').mkdir(parents=True)
        (self.root / 'lean-toolchain').write_text('leanprover/lean4:test\n', encoding='utf-8')
        (self.root / 'lake-manifest.json').write_text('{}\n', encoding='utf-8')
        (self.root / 'lakefile.toml').write_text('name = "test"\n', encoding='utf-8')
        source_files = (
            'execution_security.py',
            'model_interface.py',
            'proof_plans.py',
            'research_memory.py',
            'research_objectives.py',
            'supervised_engine.py',
            'research_store.py',
            'verification.py',
        )
        for name in source_files:
            (self.root / 'engine' / name).write_text(f'# {name}\n', encoding='utf-8')
        (self.root / 'engine' / 'retrieval' / 'search.py').write_text(
            '# search.py\n', encoding='utf-8'
        )
        self.output = self.root / '.bsd-lab' / 'supervised' / 'test-run'

    def tearDown(self):
        self.temporary.cleanup()

    def fake_verifier(
        self,
        root,
        task,
        proof_steps,
        relative_path,
        timeout_seconds=120,
        **_security,
    ):
        expected = {
            'supervised_b_relation': 'exact WeierstrassCurve.b_relation W',
            'supervised_c_relation': 'exact WeierstrassCurve.c_relation W',
            'supervised_discriminant_map': 'exact WeierstrassCurve.map_Δ W f',
            'supervised_b2_map': 'exact W.map_b₂ f',
        }[task['name']]
        source = (
            'import Mathlib\n\n'
            + task['statement']
            + ' := by\n'
            + ''.join(f'  {step}\n' for step in proof_steps)
            + f"\n#print axioms {task['name']}\n"
        )
        path = Path(root) / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding='utf-8')
        passed = proof_steps == [expected]
        return VerificationResult(
            status='passed' if passed else 'lean_error',
            output=(
                f"'{task['name']}' depends on axioms: [propext, Quot.sound]\n"
                if passed else 'error: tactic failed\n'
            ),
            file=str(relative_path),
            declaration=task['name'],
            source_sha256=sha256_text(source),
            statement_sha256=task['statement_sha256'],
            returncode=0 if passed else 1,
            axioms=('Quot.sound', 'propext') if passed else (),
            axiom_audit='passed' if passed else 'missing',
            verification_seconds=0.01,
        )

    def open_store(self, objectives=(OBJECTIVES[0],)):
        database = self.output / 'research.sqlite3'
        export = self.output / 'research.json'
        self.output.mkdir(parents=True, exist_ok=True)
        migrate_database(database, ())
        store = ResearchStore(
            self.root,
            database_path=database,
            export_path=export,
            auto_export=True,
        )
        for objective in objectives:
            store.register_task_version(objective.task, task_kind='known_result_benchmark')
        return store

    def valid_plan(self, objective, premise_id):
        context = plan_context(objective)
        return json.dumps({
            'task_id': objective.task_id,
            'task_version': objective.version,
            'statement_sha256': objective.statement_sha256,
            'catalog_fingerprint': CATALOG_FINGERPRINT,
            'steps': [{'operation': 'exact', 'premise_id': premise_id}],
        })

    def test_deterministic_experiment_is_isolated_and_exports_real_telemetry(self):
        report_path, report = run_experiment(
            root=self.root,
            output_directory=self.output,
            models=(),
            attempt_limit=4,
            model_client=FakeModelClient(()),
            catalog_factory=FakeCatalog,
            verifier=self.fake_verifier,
        )
        self.assertEqual('completed', report['status'])
        self.assertEqual(1, report['worker_count'])
        self.assertEqual(1, len(report['runs']))
        self.assertEqual(4, report['runs'][0]['verified_count'])
        self.assertTrue(report_path.is_file())
        exported = json.loads((self.output / 'research.json').read_text(encoding='utf-8'))
        self.assertEqual(1, exported['schema_version'])
        self.assertEqual(4, len(exported['research']['task_versions']))
        self.assertTrue(exported['research']['attempts'])
        self.assertEqual(
            ['completed'],
            [run['status'] for run in exported['research']['runs']],
        )
        self.assertTrue(all(
            event['classification'] == 'known_result_benchmark'
            for event in exported['events']
        ))
        self.assertFalse((self.root / 'docs' / 'research.json').exists())
        self.assertFalse((self.root / '.bsd-lab' / 'research.sqlite3').exists())

    def test_retrieval_plan_persists_provenance_and_verified_dependency(self):
        objective = OBJECTIVES[0]
        model = FakeModelClient([
            self.valid_plan(objective, 'premise-b-relation')
        ])
        catalog = FakeCatalog()
        with self.open_store() as store:
            summary = run_arm(
                store,
                self.root,
                self.output,
                catalog,
                (objective,),
                'ai_with_retrieval',
                1,
                120,
                model='qwen2.5-coder:7b',
                model_digest='model-digest',
                model_client=model,
                verifier=self.fake_verifier,
                retrieval_mode='combined',
            )
            self.assertEqual(1, summary['verified_count'])
            self.assertEqual(
                [(objective.retrieval_query, 10, 'combined')],
                catalog.search_calls,
            )
            attempt = store.public_snapshot()['research']['attempts'][0]
            self.assertEqual('verified', attempt['normalized_status'])
            self.assertEqual(2, attempt['action_schema_version'])
            self.assertEqual(CATALOG_FINGERPRINT, attempt['retrieval'][0]['catalog_fingerprint'])
            self.assertEqual('combined', attempt['retrieval'][0]['retrieval_mode'])
            dependency = next(
                item for item in attempt['artifacts'][0]['dependencies']
                if item['dependency_kind'] == 'retrieved_declaration'
            )
            self.assertEqual(
                PINNED_DECLARATIONS['premise-b-relation'].declaration_id,
                dependency['declaration_id'],
            )
            source = attempt['artifacts'][0]['source_text']
            self.assertIn('exact WeierstrassCurve.b_relation W', source)
            self.assertNotIn(self.valid_plan(objective, 'premise-b-relation'), source)

    def test_invalid_and_duplicate_model_plans_are_recorded_without_execution(self):
        objective = OBJECTIVES[0]
        invalid = json.loads(self.valid_plan(objective, 'premise-b-relation'))
        invalid['lean'] = 'sorry'
        repeated = self.valid_plan(objective, 'premise-c-relation')
        model = FakeModelClient([json.dumps(invalid), repeated, repeated])
        calls = []

        def verifier(*args, **kwargs):
            calls.append((args, kwargs))
            return self.fake_verifier(*args, **kwargs)

        with self.open_store() as store:
            first = run_arm(
                store,
                self.root,
                self.output,
                FakeCatalog(),
                (objective,),
                'ai_no_retrieval',
                1,
                120,
                model='qwen2.5-coder:7b',
                model_digest='model-digest',
                model_client=model,
                verifier=verifier,
            )
            self.assertEqual(0, first['lean_run_count'])
            self.assertEqual([], calls)
            attempt = store.connection.execute(
                'SELECT normalized_status, failure_class FROM proof_attempts'
            ).fetchone()
            self.assertEqual(('invalid_response', 'invalid_response'), tuple(attempt))

        self.output = self.root / '.bsd-lab' / 'supervised' / 'duplicate-run'
        with self.open_store() as store:
            second = run_arm(
                store,
                self.root,
                self.output,
                FakeCatalog(),
                (objective,),
                'ai_no_retrieval',
                2,
                120,
                model='qwen2.5-coder:7b',
                model_digest='model-digest',
                model_client=model,
                verifier=verifier,
            )
            self.assertEqual(1, second['lean_run_count'])
            statuses = [
                row[0] for row in store.connection.execute(
                    'SELECT normalized_status FROM proof_attempts ORDER BY attempt_number'
                )
            ]
            self.assertEqual(['lean_error', 'invalid_response'], statuses)

    def test_limits_catalog_integrity_and_storage_boundaries_are_enforced(self):
        catalog = FakeCatalog()
        validate_catalog(catalog)
        catalog.fingerprint = '0' * 64
        with self.assertRaisesRegex(SupervisedEngineError, 'fingerprint'):
            validate_catalog(catalog)
        with self.assertRaisesRegex(ValueError, 'between one and five'):
            run_experiment(
                root=self.root,
                output_directory=self.output,
                models=(),
                attempt_limit=6,
                catalog_factory=FakeCatalog,
                verifier=self.fake_verifier,
            )
        with self.assertRaisesRegex(SupervisedEngineError, 'ignored local storage'):
            run_experiment(
                root=self.root,
                output_directory=self.root / 'outside',
                models=(),
                catalog_factory=FakeCatalog,
                verifier=self.fake_verifier,
            )
        self.assertEqual(256, MODEL_OPTIONS['num_predict'])
        with self.assertRaisesRegex(ValueError, 'cannot be disabled'):
            run_experiment(
                root=self.root,
                output_directory=self.root / '.bsd-lab' / 'supervised' / 'no-isolation',
                models=(),
                catalog_factory=FakeCatalog,
                verifier=self.fake_verifier,
                require_isolation=False,
            )


if __name__ == '__main__':
    unittest.main()
