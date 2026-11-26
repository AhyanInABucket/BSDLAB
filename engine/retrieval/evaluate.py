from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics
import time

from .profiles import ROOT, canonical_json, sha256_file
from .search import Catalog


DEVELOPMENT_DATASET = ROOT / 'engine' / 'tests' / 'fixtures' / 'retrieval_development.json'
DEVELOPMENT_DATASET_SHA256 = 'a6a4a589b8fa358f683cc6177d011990c4e5d81ebd2560571251ca6d1ad858ee'
RANKING_IMPLEMENTATION = ROOT / 'engine' / 'retrieval' / 'search.py'
RANKING_IMPLEMENTATION_SHA256 = '5c26c7a5af532b63befac9be4414577403042b1da4150c286c558d2f6e1575d2'
FROZEN_EVALUATION_CONFIG = {
    'evaluation_id': 'bsd-lab-b1-development-evaluation-v1',
    'dataset_sha256': DEVELOPMENT_DATASET_SHA256,
    'ranking_implementation_sha256': RANKING_IMPLEMENTATION_SHA256,
    'ranking_tuning_status': 'closed',
    'query_count': 12,
    'mode_order': ['name', 'combined'],
    'mode_roles': {
        'name': 'provisional-baseline',
        'combined': 'experimental-alternative',
    },
    'result_limit': 10,
    'candidate_limit': 10000,
    'metric_cutoffs': [5, 10],
    'mrr_cutoff': 10,
    'latency_runs_per_query': 1,
    'determinism_repetitions': 1,
    'percentile_method': 'rounded-zero-based-index',
    'catalogs': {
        'pilot-upstream': {
            'fingerprint': 'a332651e2bb344efd1af52d15b2d412c9d0990e9701f85f6c4fc0cb29a504609',
            'manifest_sha256': 'af12d3e7ae4e1d788ac2c4fa70ca4a1a3308ba1c87de0c6977bc4cf5c2371001',
            'database_sha256': '7c613550f2cff0393b4a9b01f9456cb67c260a3de759d417c5149026d0a4153a',
        },
        'pilot-project': {
            'fingerprint': 'd035d983b3a0c43491e5d7f0c4afdcae3c02b64c170dbd463420ba6e847d636d',
            'manifest_sha256': '1c27671ed7843d3566a866bdf748130b7a68fb1236ff5a52bb1008e1a9c53172',
            'database_sha256': '87deaad7f5d4c55cf645cebb53c3818dc71584a989ad829676494fd3589a294a',
        },
    },
}
FROZEN_EVALUATION_CONFIG_SHA256 = '81f10a5e1cff950cee7ef03c8c5bd3bcd17737522df102e12a09a305fbae53aa'


def validate_frozen_evaluation_configuration():
    if sha256_file(RANKING_IMPLEMENTATION) != RANKING_IMPLEMENTATION_SHA256:
        raise RuntimeError('retrieval ranking implementation changed after freezing')
    actual_hash = hashlib.sha256(
        canonical_json(FROZEN_EVALUATION_CONFIG).encode('utf-8')
    ).hexdigest()
    if actual_hash != FROZEN_EVALUATION_CONFIG_SHA256:
        raise RuntimeError('retrieval evaluation configuration changed after freezing')


def _validate_frozen_catalogs(catalogs):
    if set(catalogs) != set(FROZEN_EVALUATION_CONFIG['catalogs']):
        raise RuntimeError('frozen retrieval catalog profile set changed')
    for name, catalog in catalogs.items():
        expected = FROZEN_EVALUATION_CONFIG['catalogs'][name]
        if catalog.fingerprint != expected['fingerprint']:
            raise RuntimeError(f'{name} catalog fingerprint changed after freezing')
        manifest_path = catalog.catalog_root / 'manifest.json'
        if sha256_file(manifest_path) != expected['manifest_sha256']:
            raise RuntimeError(f'{name} catalog manifest changed after freezing')
        if catalog.manifest.get('database_sha256') != expected['database_sha256']:
            raise RuntimeError(f'{name} catalog database changed after freezing')


def _percentile(values, percentile):
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = round((len(ordered) - 1) * percentile)
    return ordered[index]


def load_development_dataset():
    validate_frozen_evaluation_configuration()
    content = DEVELOPMENT_DATASET.read_bytes()
    actual_hash = hashlib.sha256(content).hexdigest()
    if actual_hash != DEVELOPMENT_DATASET_SHA256:
        raise RuntimeError('development retrieval dataset changed after freezing')
    payload = json.loads(content)
    if payload.get('dataset_role') != 'development-only':
        raise RuntimeError('development dataset role is invalid')
    if payload.get('independent_evaluation') is not False:
        raise RuntimeError('development dataset cannot be labeled independent')
    if len(payload.get('queries', ())) != 12:
        raise RuntimeError('development dataset must contain exactly 12 queries')
    return payload


def _query_metrics(query, result, limit):
    ranked_names = [item['name'] for item in result['results'][:limit]]
    required_groups = [set(group) for group in query['required_groups']]
    all_relevant = set().union(*required_groups)
    first_rank = next(
        (rank for rank, name in enumerate(ranked_names, start=1) if name in all_relevant),
        None,
    )
    return {
        'recall': bool(all_relevant.intersection(ranked_names)),
        'reciprocal_rank': 0.0 if first_rank is None else 1.0 / first_rank,
        'all_required_premises': all(group.intersection(ranked_names) for group in required_groups),
    }


def evaluate_development():
    dataset = load_development_dataset()
    profile_names = sorted({query['profile'] for query in dataset['queries']})
    catalogs = {name: Catalog(name) for name in profile_names}
    try:
        _validate_frozen_catalogs(catalogs)
        report = {
            'dataset_id': dataset['dataset_id'],
            'dataset_role': dataset['dataset_role'],
            'independent_evaluation': False,
            'dataset_sha256': DEVELOPMENT_DATASET_SHA256,
            'evaluation_config': FROZEN_EVALUATION_CONFIG,
            'evaluation_config_sha256': FROZEN_EVALUATION_CONFIG_SHA256,
            'catalogs': {
                name: {
                    'fingerprint': catalog.fingerprint,
                    'declaration_count': catalog.manifest['declaration_count'],
                    'usable_declaration_count': catalog.manifest['usable_declaration_count'],
                    'database_bytes': catalog.manifest['database_bytes'],
                    'build': catalog.manifest['build'],
                }
                for name, catalog in catalogs.items()
            },
            'modes': {},
        }
        for mode in FROZEN_EVALUATION_CONFIG['mode_order']:
            records = []
            latencies_ms = []
            deterministic = True
            for query in dataset['queries']:
                catalog = catalogs[query['profile']]
                started = time.perf_counter()
                result = catalog.search(
                    query['query'],
                    limit=FROZEN_EVALUATION_CONFIG['result_limit'],
                    mode=mode,
                    candidate_limit=FROZEN_EVALUATION_CONFIG['candidate_limit'],
                )
                latencies_ms.append((time.perf_counter() - started) * 1000)
                repeated = catalog.search(
                    query['query'],
                    limit=FROZEN_EVALUATION_CONFIG['result_limit'],
                    mode=mode,
                    candidate_limit=FROZEN_EVALUATION_CONFIG['candidate_limit'],
                )
                deterministic = deterministic and result == repeated
                metrics_at_5 = _query_metrics(query, result, 5)
                metrics_at_10 = _query_metrics(query, result, 10)
                records.append(
                    {
                        'id': query['id'],
                        'profile': query['profile'],
                        'top_10': [item['name'] for item in result['results']],
                        'recall_at_5': metrics_at_5['recall'],
                        'recall_at_10': metrics_at_10['recall'],
                        'reciprocal_rank': metrics_at_10['reciprocal_rank'],
                        'all_required_at_5': metrics_at_5['all_required_premises'],
                        'all_required_at_10': metrics_at_10['all_required_premises'],
                    }
                )
            query_count = len(records)
            report['modes'][mode] = {
                'role': FROZEN_EVALUATION_CONFIG['mode_roles'][mode],
                'recall_at_5': sum(item['recall_at_5'] for item in records) / query_count,
                'recall_at_10': sum(item['recall_at_10'] for item in records) / query_count,
                'mean_reciprocal_rank': (
                    sum(item['reciprocal_rank'] for item in records) / query_count
                ),
                'all_required_premises_at_5': (
                    sum(item['all_required_at_5'] for item in records) / query_count
                ),
                'all_required_premises_at_10': (
                    sum(item['all_required_at_10'] for item in records) / query_count
                ),
                'latency_ms': {
                    'mean': statistics.fmean(latencies_ms),
                    'p50': _percentile(latencies_ms, 0.50),
                    'p95': _percentile(latencies_ms, 0.95),
                    'maximum': max(latencies_ms),
                },
                'deterministic_repeated_results': deterministic,
                'queries': records,
            }
        return report
    finally:
        for catalog in catalogs.values():
            catalog.close()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Evaluate retrieval on the frozen development-only queries'
    )
    parser.add_argument('--output', type=Path)
    arguments = parser.parse_args(argv)
    report = evaluate_development()
    rendered = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + '\n'
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(rendered, encoding='utf-8')
    print(rendered, end='')


if __name__ == '__main__':
    main()
