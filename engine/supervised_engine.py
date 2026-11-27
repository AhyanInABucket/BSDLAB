"""Isolated supervised proof search over reviewed Lean actions.

The model can emit only a strict JSON plan containing approved identifiers.
Trusted code resolves those identifiers to fixed, developer-authored Lean
fragments. Experiment databases and exports stay under ignored local storage.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
import urllib.error
import urllib.request
import uuid

from execution_security import (
    DEFAULT_MEMORY_LIMIT_MB,
    DEFAULT_SESSION_SECONDS,
    ISOLATION_VERSION,
    SessionBudget,
    SessionBudgetExceeded,
    verify_isolation_available,
)
from proof_plans import PlanContext, PlanError, serialize_plan, validate_and_render
from model_interface import require_model_interface
from research_objectives import (
    CATALOG_FINGERPRINT,
    CATALOG_PROFILE,
    OBJECTIVES,
    PINNED_DECLARATIONS,
    ResearchObjective,
    validate_objectives,
)
from research_store import (
    ResearchStore,
    atomic_write_text,
    canonical_json,
    migrate_database,
    sha256_text,
)
from research_memory import ResearchMemory
from retrieval.search import Catalog
from retrieval.search_v11 import IntelligentCatalog, RETRIEVAL_VERSION
from verification import VerificationResult, verify_task_candidate


ROOT = Path(__file__).resolve().parent.parent
OLLAMA_API = 'http://127.0.0.1:11434'
SUPPORTED_MODELS = ('qwen2.5-coder:7b', 'qwen2-math:7b-instruct')
MODEL_OPTIONS = {
    'num_ctx': 4096,
    'num_predict': 256,
    'temperature': 0,
    'seed': 42,
}
MAX_ATTEMPTS = 5
DEFAULT_ATTEMPTS = 4
DEFAULT_LEAN_TIMEOUT_SECONDS = 120
RETRIEVAL_LIMIT = 10
MAX_RETRIEVAL_CONTEXT_BYTES = 24000
PLAN_SCHEMA_VERSION = 2
REPORT_SCHEMA_VERSION = 1
ARMS = ('deterministic', 'ai_no_retrieval', 'ai_with_retrieval')


class SupervisedEngineError(RuntimeError):
    pass


class CatalogAccess:
    """Small read-only adapter around the frozen B1 catalog."""

    retrieval_version = 'b1-frozen'

    def __init__(self, profile=CATALOG_PROFILE):
        self.catalog = Catalog(profile)
        self.profile = profile
        self.fingerprint = self.catalog.fingerprint

    def close(self):
        self.catalog.close()

    def __enter__(self):
        return self

    def __exit__(self, exception_type, exception, traceback):
        self.close()

    def declaration(self, name):
        row = self.catalog.connection.execute(
            """
            SELECT declaration_id, name, kind, module, signature,
                   signature_sha256, axioms_json, usable
            FROM declarations WHERE name = ?
            """,
            (name,),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result['axioms'] = json.loads(result.pop('axioms_json'))
        result['usable'] = bool(result['usable'])
        return result

    def search(self, query, limit=RETRIEVAL_LIMIT, mode='name'):
        return self.catalog.search(query, limit=limit, mode=mode)


class IntelligentCatalogAccess(CatalogAccess):
    """Read-only adapter for the frozen V1.1 experimental ranking layer."""

    retrieval_version = RETRIEVAL_VERSION

    def __init__(self, profile=CATALOG_PROFILE):
        self.catalog = IntelligentCatalog(profile)
        self.profile = profile
        self.fingerprint = self.catalog.fingerprint

    def search(self, query, limit=RETRIEVAL_LIMIT, mode='combined'):
        if mode != 'combined':
            raise ValueError('V1.1 integration uses the combined retrieval category')
        result = dict(self.catalog.search(query, limit=limit, mode='intelligent'))
        result['ranking_mode'] = result['mode']
        result['mode'] = mode
        return result


class OllamaClient:
    def __init__(self, api=OLLAMA_API):
        if api != OLLAMA_API:
            raise ValueError('supervised model access is restricted to loopback Ollama')
        self.api = api

    def _request(self, endpoint, payload=None, timeout=300):
        if endpoint not in {'/api/tags', '/api/chat'}:
            raise ValueError('unapproved Ollama endpoint')
        request = urllib.request.Request(
            self.api + endpoint,
            data=None if payload is None else canonical_json(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)

    def installed_models(self, timeout_seconds=15):
        response = self._request('/api/tags', timeout=timeout_seconds)
        models = {}
        for item in response.get('models', ()):
            name = item.get('name') or item.get('model')
            if name:
                models[name] = {
                    'name': name,
                    'digest': item.get('digest'),
                    'size': item.get('size'),
                    'modified_at': item.get('modified_at'),
                }
        return models

    def propose(self, model, prompt, schema, timeout_seconds=300):
        started = time.monotonic()
        response = self._request(
            '/api/chat',
            {
                'model': model,
                'stream': False,
                'format': schema,
                'options': MODEL_OPTIONS,
                'messages': [
                    {
                        'role': 'system',
                        'content': (
                            'You are a supervised Lean proof-planning agent. '
                            'Return exactly the requested JSON object. Select only listed '
                            'operations and premise identifiers. Never emit Lean code, paths, '
                            'imports, shell commands, or extra fields.'
                        ),
                    },
                    {'role': 'user', 'content': prompt},
                ],
            },
            timeout=timeout_seconds,
        )
        raw = response['message']['content'].strip()
        metadata = {
            'seconds': round(time.monotonic() - started, 3),
            'prompt_eval_count': response.get('prompt_eval_count'),
            'eval_count': response.get('eval_count'),
            'load_duration_ns': response.get('load_duration'),
            'prompt_eval_duration_ns': response.get('prompt_eval_duration'),
            'eval_duration_ns': response.get('eval_duration'),
        }
        return raw, metadata


def validate_catalog(catalog):
    if catalog.profile != CATALOG_PROFILE:
        raise SupervisedEngineError('approved catalog profile changed')
    if catalog.fingerprint != CATALOG_FINGERPRINT:
        raise SupervisedEngineError('approved catalog fingerprint changed')
    for premise in PINNED_DECLARATIONS.values():
        declaration = catalog.declaration(premise.name)
        expected = (
            premise.declaration_id,
            premise.name,
            premise.signature_sha256,
            True,
        )
        actual = None if declaration is None else (
            declaration['declaration_id'],
            declaration['name'],
            declaration['signature_sha256'],
            declaration['usable'],
        )
        if actual != expected:
            raise SupervisedEngineError(f'pinned declaration changed: {premise.name}')


def plan_context(objective):
    actions = {action.key: action for action in objective.actions}
    from types import MappingProxyType
    return PlanContext(
        task_id=objective.task_id,
        task_version=objective.version,
        statement_sha256=objective.statement_sha256,
        catalog_fingerprint=CATALOG_FINGERPRINT,
        actions=MappingProxyType(actions),
        max_steps=objective.max_plan_steps,
    )


def _plan_schema(context):
    no_argument = []
    premise = []
    hypothesis = []
    for action in context.actions.values():
        if action.hypothesis_id:
            hypothesis.append((action.operation, action.hypothesis_id))
        elif action.premise_id:
            premise.append((action.operation, action.premise_id))
        else:
            no_argument.append(action.operation)
    step_variants = []
    if no_argument:
        step_variants.append({
            'type': 'object',
            'properties': {'operation': {'type': 'string', 'enum': sorted(no_argument)}},
            'required': ['operation'],
            'additionalProperties': False,
        })
    by_operation = {}
    for operation, premise_id in premise:
        by_operation.setdefault(operation, []).append(premise_id)
    for operation, premise_ids in sorted(by_operation.items()):
        step_variants.append({
            'type': 'object',
            'properties': {
                'operation': {'type': 'string', 'enum': [operation]},
                'premise_id': {'type': 'string', 'enum': sorted(premise_ids)},
            },
            'required': ['operation', 'premise_id'],
            'additionalProperties': False,
        })
    by_operation = {}
    for operation, hypothesis_id in hypothesis:
        by_operation.setdefault(operation, []).append(hypothesis_id)
    for operation, hypothesis_ids in sorted(by_operation.items()):
        step_variants.append({
            'type': 'object',
            'properties': {
                'operation': {'type': 'string', 'enum': [operation]},
                'hypothesis_id': {'type': 'string', 'enum': sorted(hypothesis_ids)},
            },
            'required': ['operation', 'hypothesis_id'],
            'additionalProperties': False,
        })
    return {
        'type': 'object',
        'properties': {
            'task_id': {'type': 'string', 'enum': [context.task_id]},
            'task_version': {'type': 'integer', 'enum': [context.task_version]},
            'statement_sha256': {'type': 'string', 'enum': [context.statement_sha256]},
            'catalog_fingerprint': {'type': 'string', 'enum': [context.catalog_fingerprint]},
            'steps': {
                'type': 'array',
                'items': {'oneOf': step_variants},
                'minItems': 1,
                'maxItems': context.max_steps,
            },
        },
        'required': [
            'task_id', 'task_version', 'statement_sha256',
            'catalog_fingerprint', 'steps',
        ],
        'additionalProperties': False,
    }


def retrieve_objective(catalog, objective, mode='name'):
    started = time.monotonic()
    result = catalog.search(objective.retrieval_query, limit=RETRIEVAL_LIMIT, mode=mode)
    seconds = round(time.monotonic() - started, 6)
    if result.get('catalog_fingerprint') != CATALOG_FINGERPRINT:
        raise SupervisedEngineError('retrieval returned the wrong catalog fingerprint')
    approved_ids = {premise.declaration_id for premise in PINNED_DECLARATIONS.values()}
    context_rows = []
    context_bytes = 0
    for item in result['results']:
        row = {
            'rank': item['rank'],
            'declaration_id': item['declaration_id'],
            'name': item['name'],
            'kind': item['kind'],
            'module': item['module'],
            'signature_sha256': item['signature_sha256'],
            'axioms': item['axioms'],
        }
        if item['declaration_id'] in approved_ids:
            signature = item['signature']
            signature_bytes = len(signature.encode('utf-8'))
            if context_bytes + signature_bytes <= MAX_RETRIEVAL_CONTEXT_BYTES:
                row['signature'] = signature
                context_bytes += signature_bytes
            else:
                row['signature_omitted'] = 'context_budget'
        context_rows.append(row)
    query_record = {
        'catalog_profile': CATALOG_PROFILE,
        'catalog_fingerprint': CATALOG_FINGERPRINT,
        'query': objective.retrieval_query,
        'mode': mode,
        'result_limit': RETRIEVAL_LIMIT,
        'results': result['results'],
    }
    return query_record, context_rows, seconds


def _action_menu(objective):
    menu = []
    for action in objective.actions:
        item = {'operation': action.operation, 'action_id': action.action_id}
        if action.premise_id:
            item['premise_id'] = action.premise_id
            item['approved_declaration'] = action.declaration_name
        if action.hypothesis_id:
            item['hypothesis_id'] = action.hypothesis_id
        if action.requires_hypotheses:
            item['requires_hypotheses'] = list(action.requires_hypotheses)
        if action.produces_hypothesis:
            item['produces_hypothesis'] = action.produces_hypothesis
        menu.append(item)
    return menu


def build_prompt(objective, retrieval_context, history, research_memory=()):
    payload = {
        'classification': 'known-result benchmark; not a BSD discovery',
        'task_id': objective.task_id,
        'task_version': objective.version,
        'statement_sha256': objective.statement_sha256,
        'catalog_fingerprint': CATALOG_FINGERPRINT,
        'statement': objective.statement,
        'approved_actions': _action_menu(objective),
        'retrieval_evidence': retrieval_context,
        'previous_attempts': history,
        'research_memory': list(research_memory),
        'instruction': (
            'Choose an ordered sequence of approved actions within the step budget. '
            'Derive each required hypothesis before using it. '
            'Retrieval evidence is advisory and can be empty. '
            'Use only approved operation and premise identifiers. Return identities exactly.'
        ),
    }
    return canonical_json(payload)


def _not_executed_result(objective, relative_path, status, message):
    return VerificationResult(
        status=status,
        output=message,
        file=str(relative_path),
        declaration=objective.name,
        source_sha256=None,
        statement_sha256=objective.statement_sha256,
        returncode=None,
        axioms=(),
        axiom_audit='not_run',
        verification_seconds=0.0,
    )


def _deterministic_plans(context):
    plans = []
    if context.max_steps > 1:
        complete_steps = []
        for action in context.actions.values():
            step = {'operation': action.operation}
            if action.hypothesis_id:
                step['hypothesis_id'] = action.hypothesis_id
            elif action.premise_id:
                step['premise_id'] = action.premise_id
            complete_steps.append(step)
        if len(complete_steps) <= context.max_steps:
            plans.append(serialize_plan(context, complete_steps))
    for action in context.actions.values():
        operation = action.operation
        step = {'operation': operation}
        if action.hypothesis_id:
            step['hypothesis_id'] = action.hypothesis_id
        elif action.premise_id:
            step['premise_id'] = action.premise_id
        serialized = serialize_plan(context, [step])
        if serialized not in plans:
            plans.append(serialized)
    if len(plans) < MAX_ATTEMPTS:
        exact_steps = [
            {'operation': operation, 'premise_id': premise_id}
            for operation, premise_id in context.actions
            if premise_id and operation != 'exact_hypothesis'
        ]
        if len(exact_steps) >= 2:
            plans.append(serialize_plan(context, exact_steps[:2]))
    return tuple(plans[:MAX_ATTEMPTS])


def _dependencies(plan, retrieved_ids):
    dependencies = []
    seen = set()
    for action in plan.actions:
        if action.declaration_id is None or action.declaration_id in seen:
            continue
        seen.add(action.declaration_id)
        dependencies.append({
            'dependency_kind': (
                'retrieved_declaration'
                if action.declaration_id in retrieved_ids
                else 'lean_declaration'
            ),
            'declaration_name': action.declaration_name,
            'declaration_id': action.declaration_id,
            'catalog_fingerprint': CATALOG_FINGERPRINT,
            'signature_sha256': action.signature_sha256,
        })
    return dependencies


def _safe_component(value):
    return re.sub(r'[^A-Za-z0-9_-]+', '-', value).strip('-')[:80]


def _history_entry(number, verification, action_ids=()):
    diagnostic = verification.output[-1200:]
    return {
        'attempt': number,
        'status': verification.status,
        'action_ids': list(action_ids),
        'diagnostic': diagnostic,
    }


def run_arm(
    store,
    root,
    output_directory,
    catalog,
    objectives,
    arm,
    attempt_limit,
    lean_timeout_seconds,
    model=None,
    model_digest=None,
    model_client=None,
    verifier=verify_task_candidate,
    memory_limit_mb=DEFAULT_MEMORY_LIMIT_MB,
    session_budget=None,
    require_isolation=True,
    retrieval_mode='name',
):
    if arm not in ARMS:
        raise ValueError('unknown experimental arm')
    if not 1 <= attempt_limit <= MAX_ATTEMPTS:
        raise ValueError('attempt limit must be between one and five')
    if arm == 'deterministic' and model is not None:
        raise ValueError('deterministic arm cannot have a model')
    if arm != 'deterministic' and (model not in SUPPORTED_MODELS or model_client is None):
        raise ValueError('AI arms require an approved local model client')
    if retrieval_mode not in {'name', 'combined'}:
        raise ValueError('retrieval mode must be name or combined')
    if model_client is not None:
        require_model_interface(model_client)
    run_configuration = {
        'engine': 'supervised_engine',
        'arm': arm,
        'attempt_limit': attempt_limit,
        'lean_timeout_seconds': lean_timeout_seconds,
        'objective_ids': [objective.task_id for objective in objectives],
        'worker_count': 1,
        'memory_limit_mb': memory_limit_mb,
        'total_session_seconds': (
            None if session_budget is None else session_budget.total_seconds
        ),
        'isolation_version': ISOLATION_VERSION if require_isolation else None,
        'retrieval_profile': CATALOG_PROFILE if arm == 'ai_with_retrieval' else None,
        'retrieval_mode': retrieval_mode if arm == 'ai_with_retrieval' else None,
        'retrieval_version': (
            getattr(catalog, 'retrieval_version', 'unspecified')
            if arm == 'ai_with_retrieval' else None
        ),
        'plan_schema_version': PLAN_SCHEMA_VERSION,
    }
    model_configuration = MODEL_OPTIONS if model else {}
    run_id = store.create_run(
        run_kind='benchmark',
        research_classification='known_result_benchmark',
        model_name=model,
        model_digest=model_digest,
        model_configuration=model_configuration,
        run_configuration=run_configuration,
        worker_count=1,
    )
    summary = {
        'run_id': run_id,
        'arm': arm,
        'model': model,
        'model_digest': model_digest,
        'objectives': [],
        'attempt_limit': attempt_limit,
        'started_at': datetime.now(timezone.utc).isoformat(),
    }
    try:
        for objective in objectives:
            if session_budget is not None:
                session_budget.check()
            context = plan_context(objective)
            query_record = None
            retrieval_context = []
            retrieval_seconds = 0.0
            if arm == 'ai_with_retrieval':
                query_record, retrieval_context, retrieval_seconds = retrieve_objective(
                    catalog, objective, mode=retrieval_mode
                )
            retrieved_ids = {
                item['declaration_id']
                for item in (() if query_record is None else query_record['results'])
            }
            deterministic = _deterministic_plans(context)
            previous_attempt_id = None
            memory = ResearchMemory(store.connection)
            memory_summary = memory.prompt_summary(objective.task_id, objective.version)
            history = []
            seen_plans = set()
            objective_result = {
                'task_id': objective.task_id,
                'verified': False,
                'attempts': [],
                'retrieval_seconds': retrieval_seconds,
                'retrieved_approved_declarations': sorted(
                    retrieved_ids
                    & {premise.declaration_id for premise in PINNED_DECLARATIONS.values()}
                ),
            }
            for attempt_number in range(1, attempt_limit + 1):
                if session_budget is not None:
                    session_budget.check()
                model_metadata = {}
                raw = None
                plan = None
                plan_error = None
                if arm == 'deterministic':
                    if attempt_number <= len(deterministic):
                        raw = deterministic[attempt_number - 1]
                    else:
                        plan_error = PlanError('invalid_steps', 'deterministic plan budget exhausted')
                else:
                    prompt = build_prompt(
                        objective,
                        retrieval_context,
                        history,
                        research_memory=memory_summary,
                    )
                    try:
                        model_timeout = (
                            300
                            if session_budget is None
                            else session_budget.bounded_timeout(300)
                        )
                        raw, model_metadata = model_client.propose(
                            model,
                            prompt,
                            _plan_schema(context),
                            timeout_seconds=model_timeout,
                        )
                    except (OSError, ValueError, KeyError, urllib.error.URLError) as error:
                        plan_error = PlanError(
                            'infrastructure_error',
                            f'local model request failed: {type(error).__name__}: {error}',
                        )
                    if session_budget is not None:
                        session_budget.check()
                if raw is not None and plan_error is None:
                    try:
                        plan = validate_and_render(raw, context)
                    except PlanError as error:
                        plan_error = error
                plan_identity = None
                if plan is not None:
                    plan_identity = sha256_text(canonical_json(list(plan.steps)))
                    if plan_identity in seen_plans:
                        plan_error = PlanError('duplicate_action', 'duplicate plan in this arm')
                        plan = None
                    else:
                        prior_failure = memory.identical_mathematical_failure(
                            objective.task_id,
                            objective.version,
                            plan_identity,
                        )
                        if prior_failure is not None:
                            plan_error = PlanError(
                                'repeated_failed_strategy',
                                'identical prior mathematical or verification failure',
                            )
                            plan = None
                        else:
                            seen_plans.add(plan_identity)
                relative_path = (
                    output_directory.relative_to(root)
                    / 'proofs'
                    / _safe_component(run_id)
                    / f'{objective.task_id.lower()}-{attempt_number}.lean'
                )
                if plan_error is not None:
                    status = (
                        'forbidden_action'
                        if plan_error.code in {'forbidden_action', 'wrong_identity'}
                        else 'infrastructure_error'
                        if plan_error.code == 'infrastructure_error'
                        else 'invalid_response'
                    )
                    verification = _not_executed_result(
                        objective, relative_path, status, str(plan_error)
                    )
                    action = {
                        'schema': 'bsd-proof-plan',
                        'schema_version': PLAN_SCHEMA_VERSION,
                        'validation_code': plan_error.code,
                        'raw_response_sha256': None if raw is None else sha256_text(raw),
                        'research_memory': list(memory_summary),
                    }
                    action_ids = ()
                    dependencies = ()
                else:
                    verification = verifier(
                        root,
                        objective.task,
                        list(plan.proof_steps),
                        relative_path,
                        timeout_seconds=lean_timeout_seconds,
                        require_isolation=require_isolation,
                        experiment_directory=output_directory,
                        memory_limit_mb=memory_limit_mb,
                        session_budget=session_budget,
                    )
                    action = {
                        'schema': 'bsd-proof-plan',
                        'schema_version': PLAN_SCHEMA_VERSION,
                        'steps': list(plan.steps),
                        'action_ids': list(plan.action_ids),
                        'plan_sha256': plan_identity,
                        'hypothesis_provenance': list(plan.hypothesis_provenance),
                        'research_memory': list(memory_summary),
                    }
                    action_ids = plan.action_ids
                    dependencies = _dependencies(plan, retrieved_ids)
                retrieval_queries = () if query_record is None else (query_record,)
                budget = {
                    'attempt_limit': attempt_limit,
                    'lean_timeout_seconds': lean_timeout_seconds,
                    'max_plan_steps': objective.max_plan_steps,
                    'model_output_tokens': MODEL_OPTIONS['num_predict'] if model else 0,
                    'model_call': model_metadata,
                    'retrieval_seconds': retrieval_seconds,
                    'worker_count': 1,
                    'memory_limit_mb': memory_limit_mb,
                    'peak_rss_mb': verification.peak_rss_mb,
                    'isolation_applied': verification.isolation_applied,
                    'cleanup_succeeded': verification.cleanup_succeeded,
                    'total_session_seconds': (
                        None if session_budget is None else session_budget.total_seconds
                    ),
                    'session_elapsed_seconds': (
                        None if session_budget is None else session_budget.elapsed_seconds
                    ),
                }
                previous_attempt_id, _artifact_id = store.record_attempt(
                    run_id=run_id,
                    task=objective.task,
                    attempt_number=attempt_number,
                    selection_source=arm,
                    action=action,
                    verification=verification,
                    model_name=model,
                    model_digest=model_digest,
                    model_configuration=model_configuration,
                    budget=budget,
                    previous_attempt_id=previous_attempt_id,
                    retrieval_queries=retrieval_queries,
                    dependencies=dependencies,
                    agent='Prover',
                    worker=1,
                    research_classification='known_result_benchmark',
                )
                history.append(_history_entry(attempt_number, verification, action_ids))
                objective_result['attempts'].append({
                    'attempt': attempt_number,
                    'status': verification.status,
                    'action_ids': list(action_ids),
                    'plan_sha256': plan_identity,
                    'source_sha256': verification.source_sha256,
                    'axioms': list(verification.axioms),
                    'axiom_audit': verification.axiom_audit,
                    'lean_seconds': verification.verification_seconds,
                    'model_call': model_metadata,
                    'peak_rss_mb': verification.peak_rss_mb,
                    'isolation_applied': verification.isolation_applied,
                    'cleanup_succeeded': verification.cleanup_succeeded,
                })
                if session_budget is not None:
                    session_budget.check()
                if verification.passed:
                    objective_result['verified'] = True
                    break
            summary['objectives'].append(objective_result)
        store.finish_run(run_id, status='completed')
    except KeyboardInterrupt:
        store.finish_run(run_id, status='interrupted')
        raise
    except SessionBudgetExceeded:
        store.finish_run(run_id, status='failed')
        raise
    except Exception:
        store.finish_run(run_id, status='failed')
        raise
    summary['finished_at'] = datetime.now(timezone.utc).isoformat()
    summary['verified_count'] = sum(item['verified'] for item in summary['objectives'])
    summary['objective_count'] = len(summary['objectives'])
    summary['attempt_count'] = sum(len(item['attempts']) for item in summary['objectives'])
    summary['lean_run_count'] = sum(
        attempt['source_sha256'] is not None
        for item in summary['objectives']
        for attempt in item['attempts']
    )
    return summary


def _source_hashes(root):
    names = (
        'engine/execution_security.py',
        'engine/model_interface.py',
        'engine/proof_plans.py',
        'engine/research_memory.py',
        'engine/research_objectives.py',
        'engine/supervised_engine.py',
        'engine/research_store.py',
        'engine/verification.py',
        'engine/retrieval/search.py',
    )
    return {name: sha256_text((root / name).read_text(encoding='utf-8')) for name in names}


def _write_report(path, report):
    atomic_write_text(path, json.dumps(report, indent=2, ensure_ascii=False) + '\n')


def run_experiment(
    root=ROOT,
    output_directory=None,
    objectives=OBJECTIVES,
    models=SUPPORTED_MODELS,
    attempt_limit=DEFAULT_ATTEMPTS,
    lean_timeout_seconds=DEFAULT_LEAN_TIMEOUT_SECONDS,
    model_client=None,
    catalog_factory=CatalogAccess,
    verifier=verify_task_candidate,
    memory_limit_mb=DEFAULT_MEMORY_LIMIT_MB,
    total_session_seconds=DEFAULT_SESSION_SECONDS,
    require_isolation=True,
):
    root = Path(root).resolve()
    validate_objectives(objectives)
    if not 1 <= attempt_limit <= MAX_ATTEMPTS:
        raise ValueError('attempt limit must be between one and five')
    if not 1 <= lean_timeout_seconds <= 300:
        raise ValueError('Lean timeout must be between one and 300 seconds')
    if not 256 <= memory_limit_mb <= 8192:
        raise ValueError('memory limit must be between 256 and 8192 MB')
    if not 60 <= total_session_seconds <= 7200:
        raise ValueError('session budget must be between 60 and 7200 seconds')
    if not require_isolation:
        raise ValueError('supervised execution isolation cannot be disabled')
    models = tuple(dict.fromkeys(models))
    if any(model not in SUPPORTED_MODELS for model in models):
        raise ValueError('unsupported local model')
    local_root = root / '.bsd-lab' / 'supervised'
    if output_directory is None:
        label = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        output_directory = local_root / f'{label}-{uuid.uuid4().hex[:8]}'
    output_directory = Path(output_directory).resolve()
    try:
        output_directory.relative_to(local_root.resolve())
    except ValueError as error:
        raise SupervisedEngineError('experiment output must stay in ignored local storage') from error
    if output_directory.exists() and any(output_directory.iterdir()):
        raise SupervisedEngineError('refusing to overwrite an existing experiment directory')
    output_directory.mkdir(parents=True, exist_ok=True)
    session_budget = SessionBudget(total_session_seconds)
    if verifier is verify_task_candidate:
        verify_isolation_available(output_directory / 'security-preflight')
    database_path = output_directory / 'research.sqlite3'
    export_path = output_directory / 'research.json'
    report_path = output_directory / 'report.json'
    production_database = (root / '.bsd-lab' / 'research.sqlite3').resolve()
    production_export = (root / 'docs' / 'research.json').resolve()
    if database_path.resolve() == production_database or export_path.resolve() == production_export:
        raise SupervisedEngineError('production research storage is not an experiment target')
    migrate_database(database_path, ())
    client = model_client or OllamaClient()
    installed = (
        client.installed_models(
            timeout_seconds=session_budget.bounded_timeout(15)
        )
        if models else {}
    )
    session_budget.check()
    missing = [model for model in models if model not in installed]
    if missing:
        raise SupervisedEngineError('missing approved local models: ' + ', '.join(missing))
    report = {
        'schema_version': REPORT_SCHEMA_VERSION,
        'status': 'in_progress',
        'classification': 'known-result benchmark; not progress toward solving BSD',
        'created_at': datetime.now(timezone.utc).isoformat(),
        'worker_count': 1,
        'attempt_limit': attempt_limit,
        'lean_timeout_seconds': lean_timeout_seconds,
        'memory_limit_mb': memory_limit_mb,
        'total_session_seconds': total_session_seconds,
        'catalog_profile': CATALOG_PROFILE,
        'catalog_fingerprint': CATALOG_FINGERPRINT,
        'objective_ids': [objective.task_id for objective in objectives],
        'models': [installed[model] for model in models],
        'source_sha256': _source_hashes(root),
        'runs': [],
        'isolation': {
            'production_database_modified': False,
            'production_export_modified': False,
            'model_output_executed_as_lean': False,
            'trusted_template_resolution_only': True,
            'network_endpoint': 'loopback Ollama only',
            'lean_isolation': ISOLATION_VERSION,
            'lean_network_access': 'denied by Seatbelt',
            'lean_filesystem': 'read-only approved dependencies; experiment storage writable',
            'process_group_memory_enforced': True,
            'total_session_budget_enforced': True,
        },
    }
    _write_report(report_path, report)
    try:
        with catalog_factory(CATALOG_PROFILE) as catalog:
            validate_catalog(catalog)
            with ResearchStore(
                root,
                database_path=database_path,
                export_path=export_path,
                auto_export=True,
            ) as store:
                for objective in objectives:
                    store.register_task_version(
                        objective.task,
                        task_kind='known_result_benchmark',
                    )
                report['runs'].append(run_arm(
                    store,
                    root,
                    output_directory,
                    catalog,
                    objectives,
                    'deterministic',
                    attempt_limit,
                    lean_timeout_seconds,
                    verifier=verifier,
                    memory_limit_mb=memory_limit_mb,
                    session_budget=session_budget,
                    require_isolation=require_isolation,
                ))
                _write_report(report_path, report)
                for index, model in enumerate(models):
                    arm_order = (
                        ('ai_no_retrieval', 'ai_with_retrieval')
                        if index % 2 == 0
                        else ('ai_with_retrieval', 'ai_no_retrieval')
                    )
                    for arm in arm_order:
                        report['runs'].append(run_arm(
                            store,
                            root,
                            output_directory,
                            catalog,
                            objectives,
                            arm,
                            attempt_limit,
                            lean_timeout_seconds,
                            model=model,
                            model_digest=installed[model].get('digest'),
                            model_client=client,
                            verifier=verifier,
                            memory_limit_mb=memory_limit_mb,
                            session_budget=session_budget,
                            require_isolation=require_isolation,
                        ))
                        _write_report(report_path, report)
    except BaseException as error:
        report['status'] = 'interrupted' if isinstance(error, KeyboardInterrupt) else 'failed'
        report['failure'] = f'{type(error).__name__}: {error}'
        _write_report(report_path, report)
        raise
    report['status'] = 'completed'
    report['finished_at'] = datetime.now(timezone.utc).isoformat()
    _write_report(report_path, report)
    return report_path, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--models',
        nargs='*',
        choices=SUPPORTED_MODELS,
        default=list(SUPPORTED_MODELS),
    )
    parser.add_argument('--objectives', type=int, choices=range(1, len(OBJECTIVES) + 1), default=4)
    parser.add_argument('--attempts', type=int, choices=range(1, MAX_ATTEMPTS + 1), default=4)
    parser.add_argument('--lean-timeout', type=int, choices=range(1, 301), default=120)
    parser.add_argument('--memory-mb', type=int, choices=range(256, 8193), default=DEFAULT_MEMORY_LIMIT_MB)
    parser.add_argument(
        '--session-seconds',
        type=int,
        choices=range(60, 7201),
        default=DEFAULT_SESSION_SECONDS,
    )
    args = parser.parse_args()
    report_path, report = run_experiment(
        objectives=OBJECTIVES[:args.objectives],
        models=args.models,
        attempt_limit=args.attempts,
        lean_timeout_seconds=args.lean_timeout,
        memory_limit_mb=args.memory_mb,
        total_session_seconds=args.session_seconds,
    )
    print('Supervised benchmark:', report['status'])
    print('Report:', report_path.relative_to(ROOT))
    for run in report['runs']:
        label = run['arm'] + (f" / {run['model']}" if run['model'] else '')
        print(
            f"{label}: {run['verified_count']}/{run['objective_count']} verified; "
            f"{run['attempt_count']} attempts; {run['lean_run_count']} Lean runs"
        )
    print('Production research database and website export were not modified.')


if __name__ == '__main__':
    main()
