from __future__ import annotations

import json
import sqlite3
from pathlib import Path
import sys
import unittest


ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from research_memory import ApprovedPromotion, ResearchMemory, failure_category


class ResearchMemoryTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(':memory:')
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript("""
            CREATE TABLE proof_attempts (
              attempt_id TEXT PRIMARY KEY,
              task_id TEXT,
              task_version INTEGER,
              normalized_status TEXT,
              action_json TEXT,
              proof_source_sha256 TEXT,
              environment_fingerprint TEXT,
              created_at TEXT
            );
            CREATE TABLE proof_artifacts (
              artifact_id TEXT PRIMARY KEY,
              attempt_id TEXT,
              declaration_name TEXT,
              source_sha256 TEXT,
              statement_sha256 TEXT,
              environment_fingerprint TEXT,
              verification_status TEXT,
              axiom_audit TEXT
            );
        """)

    def tearDown(self):
        self.connection.close()

    def add_attempt(self, attempt_id, status, plan_hash):
        action = json.dumps({'plan_sha256': plan_hash, 'action_ids': ['action-one']})
        self.connection.execute(
            'INSERT INTO proof_attempts VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (
                attempt_id, 'TASK', 1, status, action, 'a' * 64,
                'b' * 64, f'2026-01-01T00:00:0{attempt_id[-1]}Z',
            ),
        )

    def test_failure_classes_and_duplicate_strategy_policy(self):
        self.assertEqual('mathematical', failure_category('lean_error'))
        self.assertEqual('infrastructure', failure_category('timeout'))
        self.add_attempt('attempt-1', 'lean_error', '1' * 64)
        self.add_attempt('attempt-2', 'timeout', '2' * 64)
        memory = ResearchMemory(self.connection)
        self.assertEqual(
            'attempt-1',
            memory.identical_mathematical_failure('TASK', 1, '1' * 64).attempt_id,
        )
        self.assertIsNone(memory.identical_mathematical_failure('TASK', 1, '2' * 64))
        summary = memory.prompt_summary('TASK', 1)
        self.assertEqual('infrastructure', summary[0]['failure_category'])

    def test_artifacts_require_explicit_hash_pinned_promotion(self):
        self.add_attempt('attempt-3', 'verified', '3' * 64)
        self.connection.execute(
            'INSERT INTO proof_artifacts VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (
                'artifact-1', 'attempt-3', 'Verified.lemma', 'a' * 64,
                'c' * 64, 'b' * 64, 'passed', 'passed',
            ),
        )
        promotion = ApprovedPromotion(
            'artifact-1', 'a' * 64, 'c' * 64, 'reviewer', '2026-01-01T00:00:00Z'
        )
        premises = ResearchMemory(self.connection, (promotion,)).approved_premises()
        self.assertEqual('Verified.lemma', premises[0]['declaration_name'])
        changed = ApprovedPromotion(
            'artifact-1', 'd' * 64, 'c' * 64, 'reviewer', '2026-01-01T00:00:00Z'
        )
        with self.assertRaisesRegex(ValueError, 'identity changed'):
            ResearchMemory(self.connection, (changed,)).approved_premises()


if __name__ == '__main__':
    unittest.main()
