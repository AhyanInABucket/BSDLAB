"""Versioned objective graph with explicit review states."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType


TERMINAL_VERIFIED = 'verified'
VALID_STATUSES = frozenset({
    'verified', 'pending', 'active', 'blocked', 'failed', 'review_required',
})


@dataclass(frozen=True, order=True)
class ObjectiveIdentity:
    task_id: str
    version: int


@dataclass(frozen=True)
class ObjectiveNode:
    identity: ObjectiveIdentity
    statement_sha256: str
    status: str
    dependencies: tuple[ObjectiveIdentity, ...] = ()
    origin: str = 'approved'

    @property
    def established(self):
        return self.status == TERMINAL_VERIFIED and self.origin == 'approved'


@dataclass(frozen=True)
class LemmaProposal:
    proposal_id: str
    parent: ObjectiveIdentity
    statement: str
    rationale: str
    proposed_dependencies: tuple[ObjectiveIdentity, ...]
    status: str = 'review_required'


class ResearchGraph:
    def __init__(self, nodes):
        by_identity = {}
        for node in nodes:
            if node.identity in by_identity:
                raise ValueError('duplicate objective identity')
            if node.status not in VALID_STATUSES:
                raise ValueError('invalid objective status')
            by_identity[node.identity] = node
        for node in by_identity.values():
            missing = set(node.dependencies) - set(by_identity)
            if missing:
                raise ValueError(f'objective has missing dependencies: {node.identity}')
        self.nodes = MappingProxyType(by_identity)
        cycles = self.cycles()
        if cycles:
            raise ValueError('objective graph contains a dependency cycle')

    def cycles(self):
        visiting = set()
        visited = set()
        cycles = []

        def visit(identity, path):
            if identity in visiting:
                start = path.index(identity)
                cycles.append(tuple(path[start:] + [identity]))
                return
            if identity in visited:
                return
            visiting.add(identity)
            for dependency in self.nodes[identity].dependencies:
                visit(dependency, path + [identity])
            visiting.remove(identity)
            visited.add(identity)

        for identity in sorted(self.nodes):
            visit(identity, [])
        return tuple(cycles)

    def ready(self):
        return tuple(
            node for identity, node in sorted(self.nodes.items())
            if node.status == 'pending'
            and all(self.nodes[dependency].established for dependency in node.dependencies)
        )

    def blocked_by(self, identity):
        node = self.nodes[identity]
        return tuple(
            dependency for dependency in node.dependencies
            if not self.nodes[dependency].established
        )


class ProposalQueue:
    def __init__(self):
        self._proposals = {}

    def submit(self, proposal):
        if proposal.status != 'review_required':
            raise ValueError('new lemma proposals must require review')
        if proposal.proposal_id in self._proposals:
            raise ValueError('duplicate lemma proposal')
        self._proposals[proposal.proposal_id] = proposal

    def pending(self):
        return tuple(self._proposals[key] for key in sorted(self._proposals))
