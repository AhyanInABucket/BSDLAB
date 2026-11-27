"""Developer-approved objectives for the supervised research-engine prototype.

These are known-result benchmarks. They are not scientific discoveries and do
not measure progress toward the Birch and Swinnerton-Dyer conjecture.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from types import MappingProxyType

from proof_plans import ApprovedAction


CATALOG_PROFILE = 'pilot-upstream'
CATALOG_FINGERPRINT = 'a332651e2bb344efd1af52d15b2d412c9d0990e9701f85f6c4fc0cb29a504609'
FROZEN_STATEMENT_HASHES = MappingProxyType({
    ('SRI-001', 1): 'aa5fd3b90dc00c91f47f502a6f8fe2ea02a89340cbcf65d83782a59e5bf4f71d',
    ('SRI-002', 1): '992c7cb1e74440ba91e0bd97d03ec84fee0b0d79d47dac145236832780cdaf38',
    ('SRI-003', 1): 'a899a21603472715abe366b5fbc2d5103284ba58c02bfe420610ea591780f95c',
    ('SRI-004', 1): '53a32f055af8dd53f777479f83923bc0915ef00604f06a4519c668bfaa1590fb',
    ('SRI-005', 1): '974181b00e5267226ae0504a9d49f781c1dec5544b829000181cf304bea7e5e4',
})


@dataclass(frozen=True)
class PinnedDeclaration:
    premise_id: str
    name: str
    declaration_id: str
    signature_sha256: str


PINNED_DECLARATIONS = MappingProxyType({
    'premise-b-relation': PinnedDeclaration(
        'premise-b-relation',
        'WeierstrassCurve.b_relation',
        'decl_903c9fd51c71f45c8216f1235ff806f3cc5aa498206fac8a95316b4b6e59454e',
        '09d8048983d5d83a9900d4e06c529a19a8d06f520f11e4cfee2ea50291a5c84a',
    ),
    'premise-c-relation': PinnedDeclaration(
        'premise-c-relation',
        'WeierstrassCurve.c_relation',
        'decl_6e5bce1fa5ada546128ab5b9b65a3d436b490c0186abc2ff6cc76e424d8bccca',
        '6cc4cd7a4a7a9fa53401962b4141fd8155a82d5d1d7c9c1aa911d83bf94f8797',
    ),
    'premise-map-discriminant': PinnedDeclaration(
        'premise-map-discriminant',
        'WeierstrassCurve.map_Δ',
        'decl_11ad995d8b2a0136eaefe1494e3480f30ef62e09565e696e3a3381a8ae203099',
        '0c4d9863fa4ddda6000d37916068375e569bda6a1fff04db2d70d2048a2d8606',
    ),
    'premise-map-b2': PinnedDeclaration(
        'premise-map-b2',
        'WeierstrassCurve.map_b₂',
        'decl_769040c62ac60d2de314853ee180870cbc29702512697c06c5ea3ef13d6db28d',
        '009bbeb027e5c5981643c7d3cefb66f567677c44cc41628f0c1fe8a7c0d726ef',
    ),
})


@dataclass(frozen=True)
class ResearchObjective:
    task_id: str
    version: int
    name: str
    statement: str
    statement_sha256: str
    program: str
    retrieval_query: str
    actions: tuple[ApprovedAction, ...]
    max_plan_steps: int = 1

    @property
    def task(self):
        return {
            'id': self.task_id,
            'version': self.version,
            'name': self.name,
            'statement': self.statement,
            'statement_sha256': self.statement_sha256,
            'imports': ('Mathlib',),
            'program': self.program,
        }


def _hash(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _no_argument_actions():
    return (
        ApprovedAction('action-rfl', 'rfl', 'rfl'),
        ApprovedAction('action-assumption', 'assumption', 'assumption'),
    )


def _premise_action(action_id, premise_id, lean_fragment):
    declaration = PINNED_DECLARATIONS[premise_id]
    return ApprovedAction(
        action_id=action_id,
        operation='exact',
        premise_id=premise_id,
        lean_fragment=lean_fragment,
        declaration_name=declaration.name,
        declaration_id=declaration.declaration_id,
        signature_sha256=declaration.signature_sha256,
    )


def _objective(task_id, name, suffix, query, premise_actions):
    version = 1
    statement = f'theorem {name} {suffix}'
    expected_hash = FROZEN_STATEMENT_HASHES[(task_id, version)]
    if _hash(statement) != expected_hash:
        raise ValueError(f'frozen statement changed for {task_id}@{version}')
    return ResearchObjective(
        task_id=task_id,
        version=version,
        name=name,
        statement=statement,
        statement_sha256=expected_hash,
        program='Supervised proof-search known-result benchmark',
        retrieval_query=query,
        actions=_no_argument_actions() + tuple(premise_actions),
    )


def _multistep_objective():
    task_id = 'SRI-005'
    version = 1
    name = 'supervised_b_relation_symmetric'
    statement = (
        'theorem supervised_b_relation_symmetric (W : WeierstrassCurve ℚ) :\n'
        '    W.b₂*W.b₆ - W.b₄^2 = 4*W.b₈'
    )
    expected_hash = FROZEN_STATEMENT_HASHES[(task_id, version)]
    if _hash(statement) != expected_hash:
        raise ValueError(f'frozen statement changed for {task_id}@{version}')
    declaration = PINNED_DECLARATIONS['premise-b-relation']
    return ResearchObjective(
        task_id=task_id,
        version=version,
        name=name,
        statement=statement,
        statement_sha256=expected_hash,
        program='Supervised multistep known-result validation objective',
        retrieval_query='symmetric Weierstrass b relation b2 b6 b4 b8',
        actions=(
            ApprovedAction(
                action_id='action-have-b-relation',
                operation='have',
                premise_id=declaration.premise_id,
                lean_fragment=(
                    'have h_b_relation : 4*W.b₈ = W.b₂*W.b₆ - W.b₄^2 := '
                    'WeierstrassCurve.b_relation W'
                ),
                declaration_name=declaration.name,
                declaration_id=declaration.declaration_id,
                signature_sha256=declaration.signature_sha256,
                produces_hypothesis='hyp-b-relation',
            ),
            ApprovedAction(
                action_id='action-exact-b-relation-symm',
                operation='exact_hypothesis',
                hypothesis_id='hyp-b-relation',
                requires_hypotheses=('hyp-b-relation',),
                lean_fragment='exact h_b_relation.symm',
            ),
        ),
        max_plan_steps=2,
    )


RELATION_ACTIONS = (
    _premise_action(
        'action-b-relation',
        'premise-b-relation',
        'exact WeierstrassCurve.b_relation W',
    ),
    _premise_action(
        'action-c-relation',
        'premise-c-relation',
        'exact WeierstrassCurve.c_relation W',
    ),
)

MAP_ACTIONS = (
    _premise_action(
        'action-map-discriminant',
        'premise-map-discriminant',
        'exact WeierstrassCurve.map_Δ W f',
    ),
    _premise_action(
        'action-map-b2',
        'premise-map-b2',
        'exact W.map_b₂ f',
    ),
)


OBJECTIVES = (
    _objective(
        'SRI-001',
        'supervised_b_relation',
        '(W : WeierstrassCurve ℚ) :\n    4*W.b₈ = W.b₂*W.b₆ - W.b₄^2',
        'Weierstrass curve b invariant relation four b8 b2 b6 b4 square',
        RELATION_ACTIONS,
    ),
    _objective(
        'SRI-002',
        'supervised_c_relation',
        '(W : WeierstrassCurve ℚ) :\n    1728*W.Δ = W.c₄^3 - W.c₆^2',
        'Weierstrass curve c invariant discriminant relation 1728 c4 cubed c6 squared',
        RELATION_ACTIONS,
    ),
    _objective(
        'SRI-003',
        'supervised_discriminant_map',
        '(W : WeierstrassCurve ℤ) (f : ℤ →+* ℚ) :\n    (W.map f).Δ = f W.Δ',
        'Weierstrass curve discriminant map ring homomorphism',
        MAP_ACTIONS,
    ),
    _objective(
        'SRI-004',
        'supervised_b2_map',
        '(W : WeierstrassCurve ℤ) (f : ℤ →+* ℚ) :\n    (W.map f).b₂ = f W.b₂',
        'Weierstrass curve b2 map ring homomorphism',
        MAP_ACTIONS,
    ),
)

MULTISTEP_OBJECTIVES = (_multistep_objective(),)


def validate_objectives(objectives=OBJECTIVES):
    identities = set()
    names = set()
    for objective in objectives:
        identity = objective.task_id, objective.version
        if identity in identities or objective.name in names:
            raise ValueError('objective identities and declaration names must be unique')
        identities.add(identity)
        names.add(objective.name)
        if _hash(objective.statement) != objective.statement_sha256:
            raise ValueError(f'statement hash mismatch for {objective.task_id}')
        if FROZEN_STATEMENT_HASHES.get(identity) != objective.statement_sha256:
            raise ValueError(f'frozen statement mismatch for {objective.task_id}')
        action_keys = [action.key for action in objective.actions]
        action_ids = [action.action_id for action in objective.actions]
        if len(action_keys) != len(set(action_keys)) or len(action_ids) != len(set(action_ids)):
            raise ValueError(f'duplicate approved action for {objective.task_id}')
        for action in objective.actions:
            if action.premise_id is None:
                continue
            pinned = PINNED_DECLARATIONS[action.premise_id]
            if (
                action.declaration_name != pinned.name
                or action.declaration_id != pinned.declaration_id
                or action.signature_sha256 != pinned.signature_sha256
            ):
                raise ValueError(f'pinned declaration mismatch for {action.action_id}')


validate_objectives()
validate_objectives(MULTISTEP_OBJECTIVES)
