from pathlib import Path
import sys
import unittest


ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from research_graph import (
    LemmaProposal,
    ObjectiveIdentity,
    ObjectiveNode,
    ProposalQueue,
    ResearchGraph,
)


class ResearchGraphTests(unittest.TestCase):
    def test_ready_nodes_require_verified_approved_dependencies(self):
        first = ObjectiveIdentity('FIRST', 1)
        second = ObjectiveIdentity('SECOND', 1)
        proposed = ObjectiveIdentity('PROPOSED', 1)
        graph = ResearchGraph((
            ObjectiveNode(first, '1' * 64, 'verified'),
            ObjectiveNode(second, '2' * 64, 'pending', (first,)),
            ObjectiveNode(proposed, '3' * 64, 'verified', origin='ai_proposed'),
        ))
        self.assertEqual((second,), tuple(node.identity for node in graph.ready()))
        self.assertFalse(graph.nodes[proposed].established)

    def test_cycles_are_rejected_and_proposals_remain_review_only(self):
        first = ObjectiveIdentity('FIRST', 1)
        second = ObjectiveIdentity('SECOND', 1)
        with self.assertRaisesRegex(ValueError, 'cycle'):
            ResearchGraph((
                ObjectiveNode(first, '1' * 64, 'pending', (second,)),
                ObjectiveNode(second, '2' * 64, 'pending', (first,)),
            ))
        queue = ProposalQueue()
        queue.submit(LemmaProposal('proposal-1', first, 'P', 'strategy', ()))
        self.assertEqual('review_required', queue.pending()[0].status)
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            queue.submit(LemmaProposal('proposal-1', first, 'P', 'strategy', ()))


if __name__ == '__main__':
    unittest.main()
