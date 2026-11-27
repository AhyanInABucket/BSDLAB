"""Read-only retrieval of prior proof strategies and approved proof artifacts."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re


HASH_RE = re.compile(r'[0-9a-f]{64}\Z')
MATHEMATICAL_FAILURES = frozenset({
    'lean_error', 'unsolved_goals', 'elaboration_mismatch', 'missing_declaration',
})
VERIFICATION_FAILURES = frozenset({
    'audit_missing', 'audit_ambiguous', 'unauthorized_axioms',
})
INFRASTRUCTURE_FAILURES = frozenset({
    'timeout', 'runner_error', 'resource_exhaustion', 'infrastructure_error',
})
INPUT_FAILURES = frozenset({'invalid_response', 'forbidden_action', 'source_rejected'})


@dataclass(frozen=True)
class StrategyRecord:
    attempt_id: str
    task_id: str
    task_version: int
    normalized_status: str
    failure_category: str | None
    plan_sha256: str | None
    action_ids: tuple[str, ...]
    source_sha256: str | None
    environment_fingerprint: str | None
    created_at: str


@dataclass(frozen=True)
class ApprovedPromotion:
    artifact_id: str
    source_sha256: str
    statement_sha256: str
    reviewed_by: str
    reviewed_at: str


def failure_category(status):
    if status in MATHEMATICAL_FAILURES:
        return 'mathematical'
    if status in VERIFICATION_FAILURES:
        return 'verification'
    if status in INFRASTRUCTURE_FAILURES:
        return 'infrastructure'
    if status in INPUT_FAILURES:
        return 'input'
    if status in {'verified', 'legacy_passed_unrevalidated'}:
        return None
    return 'unclassified'


def _plan_metadata(action_json):
    try:
        action = json.loads(action_json)
    except (TypeError, json.JSONDecodeError):
        return None, ()
    plan_hash = action.get('plan_sha256')
    if not isinstance(plan_hash, str) or not HASH_RE.fullmatch(plan_hash):
        plan_hash = None
    action_ids = action.get('action_ids', ())
    if not isinstance(action_ids, list) or not all(isinstance(item, str) for item in action_ids):
        action_ids = ()
    return plan_hash, tuple(action_ids)


class ResearchMemory:
    """Queries normalized research evidence without mutating or promoting it."""

    def __init__(self, connection, promotions=()):
        self.connection = connection
        promotions = tuple(promotions)
        self.promotions = {promotion.artifact_id: promotion for promotion in promotions}
        if len(self.promotions) != len(promotions):
            raise ValueError('duplicate approved promotion identity')

    def strategies(self, task_id, task_version, limit=25):
        if not isinstance(task_id, str) or not isinstance(task_version, int):
            raise TypeError('task identity must be text plus integer version')
        if not 1 <= limit <= 100:
            raise ValueError('memory result limit must be between 1 and 100')
        rows = self.connection.execute(
            """
            SELECT attempt_id, task_id, task_version, normalized_status, action_json,
                   proof_source_sha256, environment_fingerprint, created_at
            FROM proof_attempts
            WHERE task_id = ? AND task_version = ?
            ORDER BY created_at DESC, attempt_id DESC
            LIMIT ?
            """,
            (task_id, task_version, limit),
        ).fetchall()
        records = []
        for row in rows:
            plan_hash, action_ids = _plan_metadata(row['action_json'])
            records.append(StrategyRecord(
                attempt_id=row['attempt_id'],
                task_id=row['task_id'],
                task_version=row['task_version'],
                normalized_status=row['normalized_status'],
                failure_category=failure_category(row['normalized_status']),
                plan_sha256=plan_hash,
                action_ids=action_ids,
                source_sha256=row['proof_source_sha256'],
                environment_fingerprint=row['environment_fingerprint'],
                created_at=row['created_at'],
            ))
        return tuple(records)

    def identical_mathematical_failure(self, task_id, task_version, plan_sha256):
        if not HASH_RE.fullmatch(plan_sha256):
            raise ValueError('invalid plan fingerprint')
        return next((
            record for record in self.strategies(task_id, task_version, limit=100)
            if record.plan_sha256 == plan_sha256
            and record.failure_category in {'mathematical', 'verification'}
        ), None)

    def prompt_summary(self, task_id, task_version, limit=8):
        return tuple({
            'attempt_id': record.attempt_id,
            'status': record.normalized_status,
            'failure_category': record.failure_category,
            'plan_sha256': record.plan_sha256,
            'action_ids': list(record.action_ids),
            'source_sha256': record.source_sha256,
        } for record in self.strategies(task_id, task_version, limit=limit))

    def approved_premises(self):
        premises = []
        for artifact_id, promotion in sorted(self.promotions.items()):
            row = self.connection.execute(
                """
                SELECT artifacts.artifact_id, artifacts.declaration_name,
                       artifacts.source_sha256, artifacts.statement_sha256,
                       artifacts.environment_fingerprint, artifacts.verification_status,
                       artifacts.axiom_audit, attempts.normalized_status
                FROM proof_artifacts AS artifacts
                JOIN proof_attempts AS attempts ON attempts.attempt_id = artifacts.attempt_id
                WHERE artifacts.artifact_id = ?
                """,
                (artifact_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f'approved artifact is missing: {artifact_id}')
            if (
                row['source_sha256'] != promotion.source_sha256
                or row['statement_sha256'] != promotion.statement_sha256
            ):
                raise ValueError(f'approved artifact identity changed: {artifact_id}')
            if not (
                row['normalized_status'] == 'verified'
                and row['verification_status'] == 'passed'
                and row['axiom_audit'] == 'passed'
            ):
                raise ValueError(f'artifact is not verified for promotion: {artifact_id}')
            premises.append({
                'artifact_id': artifact_id,
                'declaration_name': row['declaration_name'],
                'source_sha256': row['source_sha256'],
                'statement_sha256': row['statement_sha256'],
                'environment_fingerprint': row['environment_fingerprint'],
                'promotion_reviewed_by': promotion.reviewed_by,
                'promotion_reviewed_at': promotion.reviewed_at,
            })
        return tuple(premises)
