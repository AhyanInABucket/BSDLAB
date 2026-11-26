import copy
from pathlib import Path
import sys
import unittest


ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from task_library import TASKS, event_matches_task, statement_sha256, task, validate_tasks


class TaskLibraryTests(unittest.TestCase):
    def test_catalog_is_frozen_and_valid(self):
        validate_tasks(TASKS)
        self.assertEqual(18, len(TASKS))
        for trusted_task in TASKS:
            self.assertEqual(
                trusted_task['statement_sha256'],
                statement_sha256(trusted_task['statement']),
            )

    def test_statement_change_requires_new_frozen_version(self):
        with self.assertRaisesRegex(ValueError, 'Statement changed'):
            task(
                1,
                'point_symmetry',
                '(x y : ℚ) (h : y^2 = x^3 - 23) :\n    y^2 = x^3 - 23',
                ['exact h'],
                'Rational points',
            )

    def test_duplicate_current_id_is_rejected(self):
        duplicate = copy.deepcopy(TASKS[:2])
        duplicate[1]['id'] = duplicate[0]['id']
        with self.assertRaisesRegex(ValueError, 'IDs must be unique'):
            validate_tasks(duplicate)

    def test_legacy_event_matches_only_frozen_version_one(self):
        trusted_task = TASKS[0]
        self.assertTrue(event_matches_task({'task': trusted_task['id']}, trusted_task))
        changed = dict(trusted_task, version=2)
        self.assertFalse(event_matches_task({'task': trusted_task['id']}, changed))

    def test_versioned_event_requires_exact_hash(self):
        trusted_task = TASKS[0]
        event = {
            'task': trusted_task['id'],
            'task_version': trusted_task['version'],
            'statement_sha256': trusted_task['statement_sha256'],
        }
        self.assertTrue(event_matches_task(event, trusted_task))
        event['statement_sha256'] = '0' * 64
        self.assertFalse(event_matches_task(event, trusted_task))


if __name__ == '__main__':
    unittest.main()
