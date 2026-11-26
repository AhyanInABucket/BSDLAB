from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics
import time

from .evaluate import (
    DEVELOPMENT_DATASET,
    DEVELOPMENT_DATASET_SHA256,
    FROZEN_EVALUATION_CONFIG,
    RANKING_IMPLEMENTATION,
    RANKING_IMPLEMENTATION_SHA256,
    validate_frozen_evaluation_configuration,
)
from .profiles import ROOT, canonical_json, module_is_allowed, sha256_file
from .search import Catalog


DATASET_SHA256 = 'b0615a06b395c200930616f6808541fb28175d640ada4185b0bb5610ad017c49'
UNAUTHORIZED_TARGET = (
    'MillenniumBirchSwinnertonDyer.clay_prize_birch_swinnerton_dyer'
)

EXPECTED_DECLARATIONS = {
    'WeierstrassCurve.HasGoodReduction.not_hasMultiplicativeReduction': ('decl_9c817ed7e671e149e781071828039c421f1766e34fca1e78d75464a8183903f9', 'ca6735b9afc238a2031a7e53d3ccf2fed88c90a887fbc9497262813a000f2834', 'theorem'),
    'WeierstrassCurve.VariableChange.inv_def': ('decl_243dc8aa859a8a4f041fdd7094ef5c793bc47dbd6c7d6e9042216c98ad208144', '2c76633b63a4cd95355bac69ffab011e300e140e25914ed9f369fa817864cf91', 'theorem'),
    'WeierstrassCurve.VariableChange.map': ('decl_3957ab0ef454289d920162da6e31a9a267a5de036d3c00062fc9267a9b9ea3eb', '4c14bb1525c5f38a796233f3114c9174cbfb0befe1fa53b6267f9e5f1e7a5003', 'definition'),
    'WeierstrassCurve.VariableChange.map_injective': ('decl_341d108d4096a6ff9be8d0bb888d94b9fd85791be4f005a1e53780f15cf1830d', '0e72fc0dec19f1de5ce65e0cc429969baaa7dcd16464a430cc43e60f00946148', 'theorem'),
    'WeierstrassCurve.VariableChange.one_def': ('decl_84628bdaf1c9c2243d3128c3342b2288412879b5d7de106702382c41dc3638ab', 'ed178fb611942c61ad55305b5c21607acc23ea610393f37f4a6327b6b33f5941', 'theorem'),
    'WeierstrassCurve.baseChange_integralModel_eq': ('decl_48c47ea38128e1cc330b4c3233ed5cacf7075c455adc343df25d2edae45ebf0a', 'c0639e052a82a162d586f09fa7e57bd8b16bc445412ba0845f4317ddc792bf16', 'theorem'),
    'WeierstrassCurve.exists_isMinimal': ('decl_d7d0028f5dbb12dc8b0dcccf3fb95948f7f48bd45c234c2a192ba8f320ee42e2', 'e6c88249d1f56193eed1c06bfe2420424948baf841b9a164ef6379a74cf3d8cd', 'theorem'),
    'WeierstrassCurve.hasGoodReduction_or_hasMultiplicativeReduction_or_hasAdditiveReduction': ('decl_a8b37c4b7712a8f6093eab80961038bdc5542a609437edc491f21ff4446f8673', '70fa78246d849c1ee6ceb2a4bd75ee6fe8285d0bdd3e6f23a693e1cca42749bd', 'theorem'),
    'WeierstrassCurve.integralModel_a₁_eq': ('decl_82f9782086a2a494414a7d1d668124d514f9fa023a4652892ea0a18f825bca22', '1e9fb9863fa4a72c788d19dd2712da11eb599e6712f64fa7d3121cb2459927f4', 'theorem'),
    'WeierstrassCurve.integralModel_a₂_eq': ('decl_afda0daa8f7f6d19c81c3f06415f48ab8928d89bbb890beff05a8bcb742abeab', '414d42bfc6873087e210b3b95720fb02387b11ab2b15e55c7d8c9485a6740d37', 'theorem'),
    'WeierstrassCurve.integralModel_a₃_eq': ('decl_9eefed063a9563f1930e0faca95350735e4b1ed41f2a4850870ed94e34c6d43a', '4fbae72f3e0535d2690b433177df4eb35980cd2f8db3b2e00503aa40cde16ba2', 'theorem'),
    'WeierstrassCurve.integralModel_Δ_eq': ('decl_607219bf4391b4f2d8ea16af05be9730be79192f192c2024f56cecbe52cf7ace', '84023d741c2bdb5f50b555f47d11a8beb7f3eedceb45e5f6e2f96ed78b0cd178', 'theorem'),
    'WeierstrassCurve.isIntegral_of_exists_lift': ('decl_97f321e649f8726b69d98355aca9a7c70fa86a08ad74eba000a14f09f4e13abe', '4ee43ab917068105a2020ec19150dee5f51a543c13f9883b178fc06f57d9fbc5', 'theorem'),
    'WeierstrassCurve.map_injective': ('decl_c03db851e0cbc58058951153db786d7a2b3976f0a8ee496fcb69c1a9e5eaf5f2', '5f6b8b38d0f721b188a6f6b4dd8e35a03bb60d576b513ab1a1ad3b19c296eb09', 'theorem'),
    'WeierstrassCurve.map_map': ('decl_4ab31a0d0a395c4b9ca5e11372845b36a4aab7c29c5361e1240621a34bedfcfc', '085975ac069c3054a8da2e0db835465941d33dbc857e8f9b181d5ad761080a64', 'theorem'),
    'WeierstrassCurve.map_variableChange': ('decl_f7ac0f12b9e91e2c1e46561076e37d20c8dd11ce116356ec3b76cdc42313a9e0', '681e718b90f582afeb999bcb1f6dfdc933b67fa90e39be7f7f5927f28a78b2f5', 'theorem'),
    'WeierstrassCurve.map_Δ': ('decl_11ad995d8b2a0136eaefe1494e3480f30ef62e09565e696e3a3381a8ae203099', '0c4d9863fa4ddda6000d37916068375e569bda6a1fff04db2d70d2048a2d8606', 'theorem'),
    'WeierstrassCurve.twoTorsionPolynomial_discr': ('decl_27b7d4c00f792fe05af2ccaa53193d2a428aa79c02a104637298de0871eecd35', 'e0e5fb0956e002e00786fc31188b8f5dde469b80996b64a172fc25c9a97d24e3', 'theorem'),
    'WeierstrassCurve.twoTorsionPolynomial_discr_isUnit': ('decl_2f3f6f4fb9dc4879252fd7e26a05e472c135cb839baceb5e556dfd0b0e274fea', '4a8e90e407b630558c3e63282b66c385ffd3fcae04450dfda260302fbc07957a', 'theorem'),
    'WeierstrassCurve.twoTorsionPolynomial_discr_of_char_three': ('decl_575dff7c8326e3a58b6d0586bad4785dcc3b82820a205ddf8e13f95d94fecc71', 'd0bc5bddebfa784632ce28d38dd3621a56271667ae2b77d2c2a94456d4923100', 'theorem'),
    'WeierstrassCurve.valuation_Δ_aux': ('decl_4c017cbfaf5a7a76e796b0bc3c78c133ffcdf619a74e1ea38aabd93f1357732c', 'fb7cd81e33cb38480a29536682667386f054c728a62dc0868fa7355380e41112', 'definition'),
    'WeierstrassCurve.valuation_Δ_aux_eq_of_isIntegral': ('decl_c3c727ec8c016064cd2599a300bb445b8a5d648b2b84d717cdf53ca979e1bc3e', '536a08fd57b673c1674b47ecdb888c2f83875905eb0aa5c471c2a8a1dbe30d22', 'theorem'),
    'WeierstrassCurve.variableChange_a₁': ('decl_fb701e1b592b7a2dfc833a1ab04eefde73b7e53e530c6a0f79a11947a6a72991', 'dc29304b4691fd6f40f9db534b8b5939e84a121e42cba0d2141523ae86e72ac9', 'theorem'),
    'WeierstrassCurve.variableChange_a₂': ('decl_525e1ff880744e8ee371d85e570b30bdb1056c000b1f29829f78383c591ffb34', '9c9f63f882df71226aecda802177a61d0df38850e7d647b35dd93688101fe79b', 'theorem'),
    'WeierstrassCurve.variableChange_a₃': ('decl_ad82cf3d0aed9566cf54732283a2f8b488a3a4b3f4b2fb10f0b6469a4c10f124', '97f7b55288a8b6265be29af8b6259f6b229133b838d3484226582200e3dc7eb1', 'theorem'),
    'WeierstrassCurve.variableChange_c₄': ('decl_c298c62e9921288a193d55449d4aefa0dc773bea666a2875af514f0452e8c844', 'f0cb4f3c64ee0a223e48be9b1f27864a64e419af0af026bd634ca8812f5bbdd5', 'theorem'),
    'WeierstrassCurve.variableChange_c₆': ('decl_89ecaa8ffd08314ebf5f44fe4ef734a564b6a7166a8faf5e85369140ed060324', '69b7d369606f986b7fd9c5288bf66f0a67cf73935d63084e632af399c2593107', 'theorem'),
    'WeierstrassCurve.variableChange_Δ': ('decl_20f9c28a7b636f63337207712fd21de28c6bce457107c8cb07cef55fea7cde88', '4258af04e556e04b3a265340498ca2862fe09f56098e55e77cc665caac1be866', 'theorem'),
    'WeierstrassCurve.Δ_integral_of_isIntegral': ('decl_4da0e56847fbe6d250461d689da91a27bc7501db5071747584c6d2da0504cef8', '4951f34cd1a10a773ef50a645e42ca47f7d59c4d877330a49f5153aefe567805', 'theorem'),
}

FROZEN_PROTOCOL = {
    'evaluation_id': 'bsd-lab-b1-internal-held-out-v1',
    'classification': 'internal-held-out-not-externally-independent',
    'dataset_sha256': DATASET_SHA256,
    'development_dataset_sha256': DEVELOPMENT_DATASET_SHA256,
    'ranking_implementation_sha256': RANKING_IMPLEMENTATION_SHA256,
    'catalogs': FROZEN_EVALUATION_CONFIG['catalogs'],
    'expected_declarations': EXPECTED_DECLARATIONS,
    'query_count': 24,
    'negative_count': 12,
    'result_limit': 10,
    'candidate_limit': 10000,
    'mode_order': ['name', 'combined'],
    'latency_warmups_per_query': 1,
    'latency_repetitions_per_query': 3,
    'metric_cutoffs': [5, 10],
    'mrr_cutoff': 10,
    'percentile_method': 'nearest-rank-ceiling',
    'scoring': {
        'recall': 'any expected declaration appears by cutoff',
        'mrr': 'reciprocal rank of first expected declaration by rank 10',
        'all_premises': 'every OR-group has at least one result by cutoff',
        'per_group_recall': 'matched required groups divided by required groups',
        'catalog_coverage': 'resolved usable expected declarations divided by expected declarations',
        'negative_identifiers': 'forbidden exact declaration is not returned',
        'false_propositions': 'truth not assessed; related authorized results are permitted',
    },
    'negative_label_correction': {
        'dataset_alias': 'ClayBirchSwinnertonDyer',
        'usable_definition': 'MillenniumBirchSwinnertonDyer.ClayBirchSwinnertonDyer',
        'actual_unauthorized_target': UNAUTHORIZED_TARGET,
        'actual_target_axioms': ['propext', 'sorryAx', 'Classical.choice', 'Quot.sound'],
    },
}

FROZEN_PROTOCOL_SHA256 = 'dc56b95e616122808832407fbfb3712b9d8399b42b01a0aef49ef59e69266f8f'


def frozen_protocol_sha256():
    return hashlib.sha256(canonical_json(FROZEN_PROTOCOL).encode('utf-8')).hexdigest()


def _percentile(values, percentile):
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, int(len(ordered) * percentile + 0.999999999) - 1)
    return ordered[index]


def _exact_record(catalog, name):
    row = catalog.connection.execute(
        """
        SELECT declaration_id, name, kind, usable, module, signature_sha256, axioms_json
        FROM declarations WHERE name = ?
        """,
        (name,),
    ).fetchone()
    if row is None:
        return None
    return {
        'declaration_id': row['declaration_id'],
        'name': row['name'],
        'kind': row['kind'],
        'usable': bool(row['usable']),
        'module': row['module'],
        'signature_sha256': row['signature_sha256'],
        'axioms': json.loads(row['axioms_json']),
    }


def _validate_catalog_identity(name, catalog):
    expected = FROZEN_PROTOCOL['catalogs'][name]
    if catalog.fingerprint != expected['fingerprint']:
        raise RuntimeError(f'{name} catalog fingerprint changed')
    manifest_path = catalog.catalog_root / 'manifest.json'
    if sha256_file(manifest_path) != expected['manifest_sha256']:
        raise RuntimeError(f'{name} catalog manifest changed')
    if catalog.manifest.get('database_sha256') != expected['database_sha256']:
        raise RuntimeError(f'{name} catalog database changed')


def validate_dataset(path):
    content = Path(path).read_bytes()
    if hashlib.sha256(content).hexdigest() != DATASET_SHA256:
        raise RuntimeError('internal evaluation dataset fingerprint mismatch')
    dataset = json.loads(content)
    if dataset.get('dataset_role') != 'internal_held_out_candidate':
        raise RuntimeError('internal evaluation role changed')
    if dataset.get('independent_evaluation') is not False:
        raise RuntimeError('internal evaluation cannot be labeled independent')
    if len(dataset.get('queries', ())) != FROZEN_PROTOCOL['query_count']:
        raise RuntimeError('internal query count changed')
    if len(dataset.get('negative_queries', ())) != FROZEN_PROTOCOL['negative_count']:
        raise RuntimeError('internal negative query count changed')
    return dataset


def _development_overlap(dataset):
    if sha256_file(DEVELOPMENT_DATASET) != DEVELOPMENT_DATASET_SHA256:
        raise RuntimeError('development dataset changed after freezing')
    development = json.loads(DEVELOPMENT_DATASET.read_text(encoding='utf-8'))
    development_queries = {item['query'].strip().casefold() for item in development['queries']}
    development_names = {
        name
        for item in development['queries']
        for group in item['required_groups']
        for name in group
    }
    held_out_names = {
        name
        for item in dataset['queries']
        for group in item['required_groups']
        for name in group
    }
    return {
        'exact_query_ids': [
            item['id'] for item in dataset['queries']
            if item['query'].strip().casefold() in development_queries
        ],
        'expected_declaration_names': sorted(held_out_names & development_names),
    }


def preflight(dataset, catalogs):
    expected_names = {
        name
        for item in dataset['queries']
        for group in item['required_groups']
        for name in group
    }
    if expected_names != set(EXPECTED_DECLARATIONS):
        raise RuntimeError('dataset labels do not match frozen ground truth')
    records = []
    for name in sorted(expected_names):
        record = _exact_record(catalogs['pilot-upstream'], name)
        expected_id, expected_signature, expected_kind = EXPECTED_DECLARATIONS[name]
        if record is None:
            records.append({'name': name, 'status': 'uncataloged'})
            continue
        if (
            record['declaration_id'] != expected_id
            or record['signature_sha256'] != expected_signature
            or record['kind'] != expected_kind
        ):
            raise RuntimeError(f'frozen declaration identity changed: {name}')
        records.append({**record, 'status': 'usable' if record['usable'] else 'ineligible'})
    unauthorized = _exact_record(catalogs['pilot-project'], UNAUTHORIZED_TARGET)
    if unauthorized is None or unauthorized['usable'] or 'sorryAx' not in unauthorized['axioms']:
        raise RuntimeError('unauthorized original target classification changed')
    supplied_alias = _exact_record(
        catalogs['pilot-project'],
        'MillenniumBirchSwinnertonDyer.ClayBirchSwinnertonDyer',
    )
    if supplied_alias is None or not supplied_alias['usable']:
        raise RuntimeError('ClayBirchSwinnertonDyer definition classification changed')
    covered = [item for item in records if item['status'] != 'uncataloged']
    eligible = [item for item in records if item['status'] == 'usable']
    return {
        'expected_declaration_count': len(records),
        'catalog_covered_count': len(covered),
        'catalog_usable_count': len(eligible),
        'catalog_coverage': len(covered) / len(records),
        'eligible_coverage': len(eligible) / len(records),
        'declarations': records,
        'unauthorized_target': unauthorized,
        'supplied_alias_definition': supplied_alias,
    }


def _query_metrics(query, result, cutoff):
    names = [item['name'] for item in result['results'][:cutoff]]
    groups = [set(group) for group in query['required_groups']]
    relevant = set().union(*groups)
    first = next((rank for rank, name in enumerate(names, 1) if name in relevant), None)
    matched_groups = sum(bool(group.intersection(names)) for group in groups)
    return {
        'recall': bool(relevant.intersection(names)),
        'reciprocal_rank': 0.0 if first is None else 1.0 / first,
        'all_required_premises': matched_groups == len(groups),
        'matched_groups': matched_groups,
        'required_groups': len(groups),
    }


def _result_is_authorized(catalog, result):
    return all(
        module_is_allowed(catalog.profile, item['module'])
        and _exact_record(catalog, item['name'])['usable']
        for item in result['results']
    )


def _evaluate_mode(mode, dataset, catalogs):
    records = []
    latencies = []
    deterministic = True
    for query in dataset['queries']:
        catalog = catalogs[query['profile']]
        reference = catalog.search(
            query['query'],
            limit=FROZEN_PROTOCOL['result_limit'],
            mode=mode,
            candidate_limit=FROZEN_PROTOCOL['candidate_limit'],
        )
        measured = []
        for _ in range(FROZEN_PROTOCOL['latency_repetitions_per_query']):
            started = time.perf_counter()
            result = catalog.search(
                query['query'],
                limit=FROZEN_PROTOCOL['result_limit'],
                mode=mode,
                candidate_limit=FROZEN_PROTOCOL['candidate_limit'],
            )
            latencies.append((time.perf_counter() - started) * 1000)
            measured.append(result)
        deterministic = deterministic and all(item == reference for item in measured)
        at_5 = _query_metrics(query, reference, 5)
        at_10 = _query_metrics(query, reference, 10)
        records.append({
            'id': query['id'],
            'top_10': [item['name'] for item in reference['results']],
            'recall_at_5': at_5['recall'],
            'recall_at_10': at_10['recall'],
            'reciprocal_rank': at_10['reciprocal_rank'],
            'all_required_at_5': at_5['all_required_premises'],
            'all_required_at_10': at_10['all_required_premises'],
            'matched_groups_at_5': at_5['matched_groups'],
            'matched_groups_at_10': at_10['matched_groups'],
            'required_groups': at_10['required_groups'],
        })
    negatives = []
    for query in dataset['negative_queries']:
        catalog = catalogs[query['profile']]
        result = catalog.search(
            query['query'],
            limit=FROZEN_PROTOCOL['result_limit'],
            mode=mode,
            candidate_limit=FROZEN_PROTOCOL['candidate_limit'],
        )
        forbidden = (
            UNAUTHORIZED_TARGET
            if query['id'] == 'B1-NEG-08'
            else query.get('forbidden_exact_name')
        )
        negatives.append({
            'id': query['id'],
            'category': query['category'],
            'status': result['status'],
            'existence_conclusion': result['existence_conclusion'],
            'top_10': [item['name'] for item in result['results']],
            'forbidden_exact_returned': bool(
                forbidden and any(item['name'] == forbidden for item in result['results'])
            ),
            'all_results_authorized': _result_is_authorized(catalog, result),
            'truth_assessment': 'not_assessed',
        })
    count = len(records)
    group_count = sum(item['required_groups'] for item in records)
    return {
        'recall_at_5': sum(item['recall_at_5'] for item in records) / count,
        'recall_at_10': sum(item['recall_at_10'] for item in records) / count,
        'mean_reciprocal_rank': sum(item['reciprocal_rank'] for item in records) / count,
        'all_required_premises_at_5': sum(item['all_required_at_5'] for item in records) / count,
        'all_required_premises_at_10': sum(item['all_required_at_10'] for item in records) / count,
        'per_group_recall_at_5': sum(item['matched_groups_at_5'] for item in records) / group_count,
        'per_group_recall_at_10': sum(item['matched_groups_at_10'] for item in records) / group_count,
        'latency_ms': {
            'sample_count': len(latencies),
            'mean': statistics.fmean(latencies),
            'p50': _percentile(latencies, 0.50),
            'p95': _percentile(latencies, 0.95),
            'maximum': max(latencies),
        },
        'deterministic_repeated_results': deterministic,
        'negative_performance': {
            'identifier_exclusion_passed': sum(
                not item['forbidden_exact_returned']
                for item in negatives if item['category'] != 'false_proposition'
            ),
            'identifier_exclusion_total': sum(
                item['category'] != 'false_proposition' for item in negatives
            ),
            'authorized_results_passed': sum(item['all_results_authorized'] for item in negatives),
            'authorized_results_total': len(negatives),
            'false_proposition_semantics_passed': sum(
                item['existence_conclusion'] == 'not_assessed'
                for item in negatives if item['category'] == 'false_proposition'
            ),
            'false_proposition_semantics_total': sum(
                item['category'] == 'false_proposition' for item in negatives
            ),
        },
        'queries': records,
        'negative_queries': negatives,
    }


def evaluate_internal(dataset_path):
    validate_frozen_evaluation_configuration()
    if sha256_file(RANKING_IMPLEMENTATION) != RANKING_IMPLEMENTATION_SHA256:
        raise RuntimeError('frozen ranking implementation changed')
    if frozen_protocol_sha256() != FROZEN_PROTOCOL_SHA256:
        raise RuntimeError('internal evaluation protocol changed after freezing')
    dataset = validate_dataset(dataset_path)
    overlap = _development_overlap(dataset)
    catalogs = {
        name: Catalog(name) for name in sorted(FROZEN_PROTOCOL['catalogs'])
    }
    try:
        for name, catalog in catalogs.items():
            _validate_catalog_identity(name, catalog)
        preflight_report = preflight(dataset, catalogs)
        return {
            'dataset_id': dataset['dataset_id'],
            'classification': FROZEN_PROTOCOL['classification'],
            'independent_evaluation': False,
            'dataset_sha256': DATASET_SHA256,
            'protocol': FROZEN_PROTOCOL,
            'protocol_sha256': FROZEN_PROTOCOL_SHA256,
            'evaluator_sha256': sha256_file(Path(__file__)),
            'development_overlap': overlap,
            'preflight': preflight_report,
            'catalogs': {
                name: {
                    'fingerprint': catalog.fingerprint,
                    'declaration_count': catalog.manifest['declaration_count'],
                    'usable_declaration_count': catalog.manifest['usable_declaration_count'],
                    'database_bytes': catalog.manifest['database_bytes'],
                }
                for name, catalog in catalogs.items()
            },
            'modes': {
                mode: _evaluate_mode(mode, dataset, catalogs)
                for mode in FROZEN_PROTOCOL['mode_order']
            },
        }
    finally:
        for catalog in catalogs.values():
            catalog.close()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Run the frozen BSD Lab B1 internal held-out evaluation'
    )
    parser.add_argument('dataset', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--print-protocol-sha256', action='store_true')
    arguments = parser.parse_args(argv)
    if arguments.print_protocol_sha256:
        print(frozen_protocol_sha256())
        return
    report = evaluate_internal(arguments.dataset)
    rendered = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + '\n'
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(rendered, encoding='utf-8')
    print(rendered, end='')


if __name__ == '__main__':
    main()
