"""Strict offline validation for untrusted mathematical contributions."""

from __future__ import annotations

import hashlib
import json
import re

from proof_plans import PlanContext, PlanError, validate_and_render


MAX_SUBMISSION_BYTES = 65536
HASH_RE = re.compile(r'[0-9a-f]{64}\Z')
TOKEN_RE = re.compile(r'[A-Za-z0-9_.:+-]{1,160}\Z')
TOP_LEVEL_FIELDS = {
    'schema', 'schema_version', 'objective', 'proof_plan', 'model',
    'dependencies', 'verification_evidence', 'reproducibility',
}


class ContributionError(ValueError):
    pass


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContributionError('duplicate JSON key')
        result[key] = value
    return result


def _reject_constant(_value):
    raise ContributionError('nonstandard JSON constant')


def _require_exact_fields(value, fields, label):
    if type(value) is not dict or set(value) != fields:
        raise ContributionError(f'{label} fields are not exact')


def _require_hash(value, label, optional=False):
    if optional and value is None:
        return
    if type(value) is not str or not HASH_RE.fullmatch(value):
        raise ContributionError(f'{label} must be a SHA-256 fingerprint')


def _require_token(value, label):
    if type(value) is not str or not TOKEN_RE.fullmatch(value):
        raise ContributionError(f'{label} is invalid')


def validate_submission(raw, approved_contexts):
    if type(raw) is not str or len(raw.encode('utf-8')) > MAX_SUBMISSION_BYTES:
        raise ContributionError('submission must be bounded UTF-8 JSON text')
    try:
        submission = json.loads(
            raw,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ContributionError('submission is not valid JSON') from error
    _require_exact_fields(submission, TOP_LEVEL_FIELDS, 'submission')
    if submission['schema'] != 'bsd-lab-offline-contribution' or submission['schema_version'] != 1:
        raise ContributionError('unsupported contribution schema')

    objective = submission['objective']
    _require_exact_fields(
        objective, {'task_id', 'task_version', 'statement_sha256'}, 'objective'
    )
    identity = objective['task_id'], objective['task_version']
    context = approved_contexts.get(identity)
    if not isinstance(context, PlanContext):
        raise ContributionError('objective identity is not approved for offline contribution')
    if objective['statement_sha256'] != context.statement_sha256:
        raise ContributionError('objective statement fingerprint changed')

    proof_plan = submission['proof_plan']
    if type(proof_plan) is not dict:
        raise ContributionError('proof plan must be a structured JSON object')
    try:
        validated_plan = validate_and_render(
            json.dumps(proof_plan, sort_keys=True, separators=(',', ':')),
            context,
        )
    except PlanError as error:
        raise ContributionError(f'unapproved proof plan: {error.code}') from error

    model = submission['model']
    _require_exact_fields(model, {'provider', 'name', 'digest', 'configuration'}, 'model')
    _require_token(model['provider'], 'model provider')
    _require_token(model['name'], 'model name')
    _require_hash(model['digest'], 'model digest', optional=True)
    if type(model['configuration']) is not dict:
        raise ContributionError('model configuration must be a JSON object')

    dependencies = submission['dependencies']
    if type(dependencies) is not list or len(dependencies) > 64:
        raise ContributionError('dependencies must be a bounded list')
    for dependency in dependencies:
        _require_exact_fields(
            dependency,
            {'declaration_id', 'signature_sha256', 'catalog_fingerprint'},
            'dependency',
        )
        _require_token(dependency['declaration_id'], 'declaration identity')
        _require_hash(dependency['signature_sha256'], 'dependency signature')
        _require_hash(dependency['catalog_fingerprint'], 'dependency catalog')

    evidence = submission['verification_evidence']
    _require_exact_fields(
        evidence,
        {'claimed_status', 'source_sha256', 'report_sha256', 'axioms'},
        'verification evidence',
    )
    if evidence['claimed_status'] not in {'not_run', 'claimed_passed', 'claimed_failed'}:
        raise ContributionError('external verification status is invalid')
    _require_hash(evidence['source_sha256'], 'claimed source', optional=True)
    _require_hash(evidence['report_sha256'], 'claimed report', optional=True)
    if type(evidence['axioms']) is not list or not all(
        type(item) is str and TOKEN_RE.fullmatch(item) for item in evidence['axioms']
    ):
        raise ContributionError('claimed axioms must be bounded identifiers')

    reproducibility = submission['reproducibility']
    _require_exact_fields(
        reproducibility,
        {'platform', 'lean_version', 'lake_manifest_sha256', 'catalog_fingerprint'},
        'reproducibility',
    )
    _require_token(reproducibility['platform'], 'platform')
    _require_token(reproducibility['lean_version'], 'Lean version')
    _require_hash(reproducibility['lake_manifest_sha256'], 'Lake manifest')
    _require_hash(reproducibility['catalog_fingerprint'], 'reproducibility catalog')

    submission_sha256 = hashlib.sha256(raw.encode('utf-8')).hexdigest()
    return {
        'status': 'validated_untrusted_submission',
        'execution_authorized': False,
        'promotion_authorized': False,
        'submission_sha256': submission_sha256,
        'objective': dict(objective),
        'action_ids': list(validated_plan.action_ids),
        'hypothesis_provenance': list(validated_plan.hypothesis_provenance),
        'claimed_verification_status': evidence['claimed_status'],
    }
