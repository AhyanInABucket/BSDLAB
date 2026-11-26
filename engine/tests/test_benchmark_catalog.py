from pathlib import Path
import sys
import unittest


ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from proof_benchmark import FROZEN_BENCHMARK_HASHES, TASKS
from verification import sha256_text


class BenchmarkCatalogTests(unittest.TestCase):
    def test_benchmark_statements_are_frozen(self):
        self.assertEqual(6, len(TASKS))
        self.assertEqual(len(TASKS), len({task['id'] for task in TASKS}))
        for task in TASKS:
            self.assertEqual(task['statement_sha256'], sha256_text(task['statement']))
            self.assertEqual(
                task['statement_sha256'],
                FROZEN_BENCHMARK_HASHES[(task['id'], task['version'])],
            )


if __name__ == '__main__':
    unittest.main()
