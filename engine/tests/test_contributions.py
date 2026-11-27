from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest
from types import MappingProxyType


ENGINE = Path(__file__).resolve().parents[1]
ROOT = ENGINE.parent
sys.path.insert(0, str(ENGINE))

from contributions import ContributionError, validate_submission
from proof_plans import ApprovedAction, PlanContext
from research_objectives import MULTISTEP_OBJECTIVES
from supervised_engine import plan_context


class ContributionTests(unittest.TestCase):
    def setUp(self):
        self.context = PlanContext(
            task_id='SRI-TEST',
            task_version=1,
            statement_sha256='a' * 64,
            catalog_fingerprint='b' * 64,
            actions=MappingProxyType({
                ('exact', 'premise-one'): ApprovedAction(
                    'action-one', 'exact', 'exact Trusted.one',
                    premise_id='premise-one',
                ),
            }),
        )
        self.submission = {
            'schema': 'bsd-lab-offline-contribution',
            'schema_version': 1,
            'objective': {
                'task_id': 'SRI-TEST',
                'task_version': 1,
                'statement_sha256': 'a' * 64,
            },
            'proof_plan': {
                'task_id': 'SRI-TEST',
                'task_version': 1,
                'statement_sha256': 'a' * 64,
                'catalog_fingerprint': 'b' * 64,
                'steps': [{'operation': 'exact', 'premise_id': 'premise-one'}],
            },
            'model': {
                'provider': 'local',
                'name': 'contributor-model',
                'digest': None,
                'configuration': {'temperature': 0},
            },
            'dependencies': [{
                'declaration_id': 'decl_' + 'c' * 64,
                'signature_sha256': 'd' * 64,
                'catalog_fingerprint': 'b' * 64,
            }],
            'verification_evidence': {
                'claimed_status': 'claimed_passed',
                'source_sha256': 'e' * 64,
                'report_sha256': 'f' * 64,
                'axioms': ['propext'],
            },
            'reproducibility': {
                'platform': 'macOS-arm64',
                'lean_version': 'v4.19.0',
                'lake_manifest_sha256': '1' * 64,
                'catalog_fingerprint': 'b' * 64,
            },
        }

    def test_valid_submission_is_data_only_and_never_promoted(self):
        result = validate_submission(
            json.dumps(self.submission),
            {('SRI-TEST', 1): self.context},
        )
        self.assertEqual('validated_untrusted_submission', result['status'])
        self.assertFalse(result['execution_authorized'])
        self.assertFalse(result['promotion_authorized'])
        self.assertEqual(['action-one'], result['action_ids'])

    def test_unknown_objective_raw_lean_and_extra_fields_are_rejected(self):
        unknown = json.loads(json.dumps(self.submission))
        unknown['objective']['task_id'] = 'UNKNOWN'
        with self.assertRaisesRegex(ContributionError, 'not approved'):
            validate_submission(json.dumps(unknown), {('SRI-TEST', 1): self.context})
        raw = json.loads(json.dumps(self.submission))
        raw['proof_plan']['lean'] = 'sorry'
        with self.assertRaisesRegex(ContributionError, 'unapproved proof plan'):
            validate_submission(json.dumps(raw), {('SRI-TEST', 1): self.context})
        extra = json.loads(json.dumps(self.submission))
        extra['execute'] = True
        with self.assertRaisesRegex(ContributionError, 'fields are not exact'):
            validate_submission(json.dumps(extra), {('SRI-TEST', 1): self.context})

    def test_unsupported_objective_version_is_rejected(self):
        unsupported = json.loads(json.dumps(self.submission))
        unsupported['objective']['task_version'] = 2
        unsupported['proof_plan']['task_version'] = 2
        with self.assertRaisesRegex(ContributionError, 'not approved'):
            validate_submission(
                json.dumps(unsupported),
                {('SRI-TEST', 1): self.context},
            )

    def test_malformed_and_unsupported_schema_submissions_are_rejected(self):
        with self.assertRaisesRegex(ContributionError, 'not valid JSON'):
            validate_submission('{"schema":', {('SRI-TEST', 1): self.context})
        unsupported = json.loads(json.dumps(self.submission))
        unsupported['schema_version'] = 2
        with self.assertRaisesRegex(ContributionError, 'unsupported contribution schema'):
            validate_submission(
                json.dumps(unsupported),
                {('SRI-TEST', 1): self.context},
            )

    def test_repository_multistep_example_validates_without_execution_authority(self):
        objective = MULTISTEP_OBJECTIVES[0]
        raw = (
            ROOT / 'examples' / 'contributions' / 'sri-005-multistep.example.json'
        ).read_text(encoding='utf-8')
        result = validate_submission(
            raw,
            {(objective.task_id, objective.version): plan_context(objective)},
        )
        self.assertEqual(
            ['action-have-b-relation', 'action-exact-b-relation-symm'],
            result['action_ids'],
        )
        self.assertFalse(result['execution_authorized'])


if __name__ == '__main__':
    unittest.main()
