from pathlib import Path
import sys
import unittest


ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from research_objectives import (
    CATALOG_FINGERPRINT,
    CATALOG_PROFILE,
    FROZEN_STATEMENT_HASHES,
    MULTISTEP_OBJECTIVES,
    OBJECTIVES,
    PINNED_DECLARATIONS,
    validate_objectives,
)


class ResearchObjectiveTests(unittest.TestCase):
    def test_objective_identities_statements_and_actions_are_frozen(self):
        validate_objectives()
        self.assertEqual(4, len(OBJECTIVES))
        self.assertEqual(4, len({item.task_id for item in OBJECTIVES}))
        self.assertEqual(4, len({item.name for item in OBJECTIVES}))
        for objective in OBJECTIVES:
            self.assertEqual(
                FROZEN_STATEMENT_HASHES[(objective.task_id, objective.version)],
                objective.statement_sha256,
            )
            self.assertEqual(('Mathlib',), objective.task['imports'])
            self.assertEqual(1, objective.max_plan_steps)
            self.assertTrue(all('\n' not in action.lean_fragment for action in objective.actions))

    def test_catalog_and_declaration_identities_are_pinned(self):
        self.assertEqual('pilot-upstream', CATALOG_PROFILE)
        self.assertRegex(CATALOG_FINGERPRINT, r'^[0-9a-f]{64}$')
        self.assertEqual(4, len(PINNED_DECLARATIONS))
        for premise_id, declaration in PINNED_DECLARATIONS.items():
            self.assertEqual(premise_id, declaration.premise_id)
            self.assertTrue(declaration.declaration_id.startswith('decl_'))
            self.assertEqual(69, len(declaration.declaration_id))
            self.assertRegex(declaration.signature_sha256, r'^[0-9a-f]{64}$')

    def test_multistep_objective_is_separate_reviewed_and_frozen(self):
        self.assertEqual(1, len(MULTISTEP_OBJECTIVES))
        objective = MULTISTEP_OBJECTIVES[0]
        self.assertEqual('SRI-005', objective.task_id)
        self.assertEqual(2, objective.max_plan_steps)
        self.assertEqual(('have', 'exact_hypothesis'), tuple(
            action.operation for action in objective.actions
        ))
        self.assertEqual(
            FROZEN_STATEMENT_HASHES[(objective.task_id, objective.version)],
            objective.statement_sha256,
        )


if __name__ == '__main__':
    unittest.main()
