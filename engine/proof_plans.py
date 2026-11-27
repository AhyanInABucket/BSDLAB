"""Strict structured proof plans resolved only through reviewed Lean fragments.

Model text is parsed as identifiers. It is never interpolated into Lean source.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from types import MappingProxyType


MAX_PLAN_BYTES = 8192
MAX_PLAN_STEPS = 8
HASH_RE = re.compile(r'[0-9a-f]{64}\Z')
TOKEN_RE = re.compile(r'[A-Za-z0-9_-]{1,128}\Z')
NO_ARGUMENT_OPERATIONS = frozenset({'assumption', 'rfl', 'intro'})
PREMISE_OPERATIONS = frozenset({'apply', 'exact', 'rw', 'have'})
HYPOTHESIS_OPERATIONS = frozenset({'exact_hypothesis'})


class PlanError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ApprovedAction:
    action_id: str
    operation: str
    lean_fragment: str
    premise_id: str | None = None
    declaration_name: str | None = None
    declaration_id: str | None = None
    signature_sha256: str | None = None
    hypothesis_id: str | None = None
    requires_hypotheses: tuple[str, ...] = ()
    produces_hypothesis: str | None = None

    @property
    def key(self):
        return self.operation, self.premise_id or self.hypothesis_id or ''


@dataclass(frozen=True)
class PlanContext:
    task_id: str
    task_version: int
    statement_sha256: str
    catalog_fingerprint: str
    actions: MappingProxyType
    max_steps: int = MAX_PLAN_STEPS


@dataclass(frozen=True)
class ValidatedPlan:
    steps: tuple[dict, ...]
    actions: tuple[ApprovedAction, ...]

    @property
    def proof_steps(self):
        return tuple(action.lean_fragment for action in self.actions)

    @property
    def action_ids(self):
        return tuple(action.action_id for action in self.actions)

    @property
    def hypothesis_provenance(self):
        return tuple(
            {
                'hypothesis_id': action.produces_hypothesis,
                'action_id': action.action_id,
                'premise_id': action.premise_id,
                'declaration_id': action.declaration_id,
            }
            for action in self.actions
            if action.produces_hypothesis is not None
        )


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise PlanError('invalid_json', 'duplicate JSON key')
        result[key] = value
    return result


def _reject_constant(_value):
    raise PlanError('invalid_json', 'nonstandard JSON constant')


def _load_plan(raw):
    if type(raw) is not str:
        raise PlanError('invalid_json', 'proof plan must be text')
    try:
        encoded = raw.encode('utf-8')
    except UnicodeError as error:
        raise PlanError('invalid_json', 'proof plan is not valid UTF-8') from error
    if len(encoded) > MAX_PLAN_BYTES:
        raise PlanError('invalid_json', 'proof plan exceeds the byte limit')
    try:
        return json.loads(
            raw,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except PlanError:
        raise
    except (ValueError, RecursionError, UnicodeError) as error:
        raise PlanError('invalid_json', 'proof plan is not valid JSON') from error


def _validate_context(context):
    if type(context.task_id) is not str or not TOKEN_RE.fullmatch(context.task_id):
        raise ValueError('invalid trusted task identifier')
    if type(context.task_version) is not int or context.task_version < 1:
        raise ValueError('invalid trusted task version')
    if not HASH_RE.fullmatch(context.statement_sha256):
        raise ValueError('invalid trusted statement hash')
    if not HASH_RE.fullmatch(context.catalog_fingerprint):
        raise ValueError('invalid trusted catalog fingerprint')
    if not 1 <= context.max_steps <= MAX_PLAN_STEPS:
        raise ValueError('invalid trusted step budget')
    for key, action in context.actions.items():
        if key != action.key:
            raise ValueError('trusted action key mismatch')
        if not TOKEN_RE.fullmatch(action.action_id):
            raise ValueError('invalid trusted action identifier')
        if action.operation not in (
            NO_ARGUMENT_OPERATIONS | PREMISE_OPERATIONS | HYPOTHESIS_OPERATIONS
        ):
            raise ValueError('invalid trusted action operation')
        if '\n' in action.lean_fragment or '\r' in action.lean_fragment:
            raise ValueError('trusted Lean fragments must be single-line')
        identifiers = (
            (action.hypothesis_id,) + action.requires_hypotheses
            + ((action.produces_hypothesis,) if action.produces_hypothesis else ())
        )
        if any(identifier is not None and not TOKEN_RE.fullmatch(identifier) for identifier in identifiers):
            raise ValueError('invalid trusted hypothesis identifier')
        if action.operation == 'have' and (
            action.premise_id is None or action.produces_hypothesis is None
        ):
            raise ValueError('trusted have action requires a premise and output hypothesis')
        if action.operation == 'exact_hypothesis' and (
            action.hypothesis_id is None
            or action.requires_hypotheses != (action.hypothesis_id,)
        ):
            raise ValueError('trusted hypothesis action has inconsistent requirements')


def validate_and_render(raw, context):
    """Validate a model plan and return only developer-reviewed fragments."""
    _validate_context(context)
    plan = _load_plan(raw)
    fields = {
        'task_id',
        'task_version',
        'statement_sha256',
        'catalog_fingerprint',
        'steps',
    }
    if type(plan) is not dict or set(plan) != fields:
        raise PlanError('invalid_fields', 'proof plan fields are not exact')
    if type(plan['task_id']) is not str or plan['task_id'] != context.task_id:
        raise PlanError('wrong_identity', 'proof plan has the wrong task identifier')
    if type(plan['task_version']) is not int or plan['task_version'] != context.task_version:
        raise PlanError('wrong_identity', 'proof plan has the wrong task version')
    for key in ('statement_sha256', 'catalog_fingerprint'):
        value = plan[key]
        if type(value) is not str or not HASH_RE.fullmatch(value):
            raise PlanError('wrong_identity', f'proof plan has an invalid {key}')
        if value != getattr(context, key):
            raise PlanError('wrong_identity', f'proof plan has the wrong {key}')
    steps = plan['steps']
    if type(steps) is not list or not 1 <= len(steps) <= context.max_steps:
        raise PlanError('invalid_steps', 'proof plan step count is outside the budget')
    approved = dict(context.actions)
    normalized_steps = []
    actions = []
    seen = set()
    available_hypotheses = set()
    for index, step in enumerate(steps):
        if type(step) is not dict or type(step.get('operation')) is not str:
            raise PlanError('forbidden_action', 'proof plan step is not structured')
        operation = step['operation']
        if operation in NO_ARGUMENT_OPERATIONS and set(step) == {'operation'}:
            key = operation, ''
            normalized = {'operation': operation}
        elif operation in PREMISE_OPERATIONS and set(step) == {'operation', 'premise_id'}:
            premise_id = step['premise_id']
            if type(premise_id) is not str or not TOKEN_RE.fullmatch(premise_id):
                raise PlanError('forbidden_action', 'premise identifier is invalid')
            key = operation, premise_id
            normalized = {'operation': operation, 'premise_id': premise_id}
        elif operation in HYPOTHESIS_OPERATIONS and set(step) == {
            'operation', 'hypothesis_id'
        }:
            hypothesis_id = step['hypothesis_id']
            if type(hypothesis_id) is not str or not TOKEN_RE.fullmatch(hypothesis_id):
                raise PlanError('forbidden_action', 'hypothesis identifier is invalid')
            key = operation, hypothesis_id
            normalized = {'operation': operation, 'hypothesis_id': hypothesis_id}
        else:
            raise PlanError('forbidden_action', 'operation or step fields are not allowed')
        if key not in approved:
            raise PlanError('forbidden_action', 'action is not reviewed for this task version')
        if key in seen:
            raise PlanError('duplicate_action', 'proof plan repeats an action')
        seen.add(key)
        action = approved[key]
        missing = set(action.requires_hypotheses) - available_hypotheses
        if missing:
            raise PlanError(
                'invalid_sequence',
                'proof plan uses a hypothesis before its reviewed derivation',
            )
        if action.produces_hypothesis is not None:
            if action.produces_hypothesis in available_hypotheses:
                raise PlanError('invalid_sequence', 'proof plan redefines a hypothesis')
            if index == len(steps) - 1:
                raise PlanError('invalid_sequence', 'proof plan ends with an open goal')
            available_hypotheses.add(action.produces_hypothesis)
        normalized_steps.append(normalized)
        actions.append(action)
    return ValidatedPlan(tuple(normalized_steps), tuple(actions))


def serialize_plan(context, steps):
    payload = {
        'task_id': context.task_id,
        'task_version': context.task_version,
        'statement_sha256': context.statement_sha256,
        'catalog_fingerprint': context.catalog_fingerprint,
        'steps': list(steps),
    }
    return json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
