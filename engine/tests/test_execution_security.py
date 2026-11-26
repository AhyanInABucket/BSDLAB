from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest


ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from execution_security import (
    SessionBudget,
    SessionBudgetExceeded,
    build_seatbelt_profile,
)


class FakeClock:
    def __init__(self):
        self.value = 100.0

    def __call__(self):
        return self.value


class ExecutionSecurityTests(unittest.TestCase):
    def test_session_budget_bounds_calls_and_fails_closed(self):
        clock = FakeClock()
        budget = SessionBudget(30, clock=clock)
        self.assertEqual(30, budget.remaining_seconds)
        self.assertEqual(20, budget.bounded_timeout(20))
        clock.value += 25
        self.assertEqual(5, budget.bounded_timeout(20))
        clock.value += 5
        with self.assertRaises(SessionBudgetExceeded):
            budget.check()

    def test_seatbelt_profile_is_deny_by_default_and_path_scoped(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / 'lean'
            dependency = root / 'dependency'
            writable = root / 'experiment'
            executable.write_text('', encoding='utf-8')
            dependency.mkdir()
            writable.mkdir()
            profile = build_seatbelt_profile(executable, (dependency,), writable)
        self.assertIn('(deny default)', profile)
        self.assertIn('(deny network*)', profile)
        self.assertIn('(allow process-exec', profile)
        self.assertNotIn('(allow process-fork)', profile)
        self.assertIn(str(dependency), profile)
        self.assertIn(str(writable), profile)
        self.assertNotIn(str(Path.home() / 'Documents'), profile)


if __name__ == '__main__':
    unittest.main()
