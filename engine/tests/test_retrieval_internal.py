import unittest

from retrieval.evaluate_internal import (
    FROZEN_PROTOCOL,
    EXPECTED_DECLARATIONS,
    _percentile,
    _query_metrics,
    frozen_protocol_sha256,
)


class InternalRetrievalEvaluationTests(unittest.TestCase):
    def test_ground_truth_inventory_is_frozen(self):
        self.assertEqual(len(EXPECTED_DECLARATIONS), 29)
        self.assertEqual(FROZEN_PROTOCOL['query_count'], 24)
        self.assertEqual(FROZEN_PROTOCOL['negative_count'], 12)
        self.assertEqual(
            FROZEN_PROTOCOL['classification'],
            'internal-held-out-not-externally-independent',
        )

    def test_protocol_hash_is_deterministic(self):
        self.assertEqual(frozen_protocol_sha256(), frozen_protocol_sha256())

    def test_group_metrics_use_or_within_and_across_groups(self):
        query = {'required_groups': [['A', 'B'], ['C']]}
        result = {'results': [{'name': 'B'}, {'name': 'C'}]}
        metrics = _query_metrics(query, result, 10)
        self.assertTrue(metrics['recall'])
        self.assertTrue(metrics['all_required_premises'])
        self.assertEqual(metrics['matched_groups'], 2)
        self.assertEqual(metrics['reciprocal_rank'], 1.0)

    def test_partial_group_coverage_is_not_complete(self):
        query = {'required_groups': [['A'], ['B']]}
        result = {'results': [{'name': 'A'}]}
        metrics = _query_metrics(query, result, 10)
        self.assertTrue(metrics['recall'])
        self.assertFalse(metrics['all_required_premises'])
        self.assertEqual(metrics['matched_groups'], 1)

    def test_nearest_rank_percentile(self):
        self.assertEqual(_percentile([1, 2, 3, 4], 0.50), 2)
        self.assertEqual(_percentile([1, 2, 3, 4], 0.95), 4)


if __name__ == '__main__':
    unittest.main()
