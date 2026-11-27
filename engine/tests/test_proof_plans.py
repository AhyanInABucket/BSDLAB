import json
from pathlib import Path
import sys
import unittest
from types import MappingProxyType


ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from proof_plans import (
    ApprovedAction,
    MAX_PLAN_BYTES,
    PlanContext,
    PlanError,
    serialize_plan,
    validate_and_render,
)


class ProofPlanTests(unittest.TestCase):
    def setUp(self):
        self.context = PlanContext(
            task_id='SRI-TEST',
            task_version=1,
            statement_sha256='a' * 64,
            catalog_fingerprint='b' * 64,
            actions=MappingProxyType({
                ('assumption', ''): ApprovedAction(
                    'action-assumption', 'assumption', 'assumption'
                ),
                ('exact', 'premise-one'): ApprovedAction(
                    'action-exact-one',
                    'exact',
                    'exact Trusted.theorem h',
                    premise_id='premise-one',
                    declaration_name='Trusted.theorem',
                    declaration_id='decl_' + 'c' * 64,
                    signature_sha256='d' * 64,
                ),
            }),
            max_steps=2,
        )
        self.steps = [
            {'operation': 'exact', 'premise_id': 'premise-one'},
            {'operation': 'assumption'},
        ]

    def render(self, raw=None):
        raw = raw if raw is not None else serialize_plan(self.context, self.steps)
        return validate_and_render(raw, self.context)

    def assert_rejected(self, payload, code=None):
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        with self.assertRaises(PlanError) as raised:
            self.render(raw)
        if code is not None:
            self.assertEqual(code, raised.exception.code)

    def payload(self):
        return {
            'task_id': self.context.task_id,
            'task_version': self.context.task_version,
            'statement_sha256': self.context.statement_sha256,
            'catalog_fingerprint': self.context.catalog_fingerprint,
            'steps': list(self.steps),
        }

    def test_valid_plan_returns_only_reviewed_fragments(self):
        plan = self.render()
        self.assertEqual(
            ('exact Trusted.theorem h', 'assumption'),
            plan.proof_steps,
        )
        self.assertEqual(('action-exact-one', 'action-assumption'), plan.action_ids)
        self.assertEqual(self.render(), self.render())

    def test_wrong_task_version_hash_and_catalog_are_rejected(self):
        for key, value in (
            ('task_id', 'other'),
            ('task_version', 2),
            ('task_version', True),
            ('statement_sha256', 'e' * 64),
            ('catalog_fingerprint', 'f' * 64),
        ):
            payload = self.payload()
            payload[key] = value
            self.assert_rejected(payload, 'wrong_identity')

    def test_extra_fields_raw_text_and_unknown_actions_are_rejected(self):
        payload = self.payload()
        payload['lean'] = 'sorry'
        self.assert_rejected(payload, 'invalid_fields')
        payload = self.payload()
        payload['steps'] = [{'operation': 'exact', 'premise_id': 'premise-one\n#eval 1'}]
        self.assert_rejected(payload, 'forbidden_action')
        payload = self.payload()
        payload['steps'] = [{'operation': 'exact', 'premise_id': 'premise-two'}]
        self.assert_rejected(payload, 'forbidden_action')
        payload = self.payload()
        payload['steps'] = [{'operation': 'run_tac'}]
        self.assert_rejected(payload, 'forbidden_action')

    def test_duplicate_keys_constants_actions_and_step_budgets_are_rejected(self):
        self.assert_rejected(
            '{"task_id":"a","task_id":"b"}',
            'invalid_json',
        )
        self.assert_rejected('{"task_version":NaN}', 'invalid_json')
        payload = self.payload()
        payload['steps'] = [payload['steps'][0], payload['steps'][0]]
        self.assert_rejected(payload, 'duplicate_action')
        payload = self.payload()
        payload['steps'] = []
        self.assert_rejected(payload, 'invalid_steps')
        payload = self.payload()
        payload['steps'] *= 2
        self.assert_rejected(payload, 'invalid_steps')
        self.assert_rejected(' ' * (MAX_PLAN_BYTES + 1), 'invalid_json')

    def test_reviewed_hypothesis_derivation_requires_valid_order(self):
        context = PlanContext(
            task_id='SRI-MULTI',
            task_version=1,
            statement_sha256='1' * 64,
            catalog_fingerprint='2' * 64,
            actions=MappingProxyType({
                ('have', 'premise-relation'): ApprovedAction(
                    'action-have',
                    'have',
                    'have h_relation : P := Trusted.relation',
                    premise_id='premise-relation',
                    declaration_name='Trusted.relation',
                    declaration_id='decl_' + '3' * 64,
                    signature_sha256='4' * 64,
                    produces_hypothesis='hyp-relation',
                ),
                ('exact_hypothesis', 'hyp-relation'): ApprovedAction(
                    'action-close',
                    'exact_hypothesis',
                    'exact h_relation',
                    hypothesis_id='hyp-relation',
                    requires_hypotheses=('hyp-relation',),
                ),
            }),
            max_steps=2,
        )
        valid = serialize_plan(context, [
            {'operation': 'have', 'premise_id': 'premise-relation'},
            {'operation': 'exact_hypothesis', 'hypothesis_id': 'hyp-relation'},
        ])
        plan = validate_and_render(valid, context)
        self.assertEqual(
            ('have h_relation : P := Trusted.relation', 'exact h_relation'),
            plan.proof_steps,
        )
        self.assertEqual('hyp-relation', plan.hypothesis_provenance[0]['hypothesis_id'])
        invalid = serialize_plan(context, [
            {'operation': 'exact_hypothesis', 'hypothesis_id': 'hyp-relation'},
            {'operation': 'have', 'premise_id': 'premise-relation'},
        ])
        with self.assertRaisesRegex(PlanError, 'before its reviewed derivation'):
            validate_and_render(invalid, context)
        open_goal = serialize_plan(
            context, [{'operation': 'have', 'premise_id': 'premise-relation'}]
        )
        with self.assertRaisesRegex(PlanError, 'open goal'):
            validate_and_render(open_goal, context)


if __name__ == '__main__':
    unittest.main()
