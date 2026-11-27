import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.retrieval.catalog import (
    CatalogBuildError,
    _validate_extraction,
    create_database,
)
from engine.retrieval.evaluate import (
    DEVELOPMENT_DATASET_SHA256,
    FROZEN_EVALUATION_CONFIG,
    FROZEN_EVALUATION_CONFIG_SHA256,
    RANKING_IMPLEMENTATION,
    RANKING_IMPLEMENTATION_SHA256,
    load_development_dataset,
    validate_frozen_evaluation_configuration,
)
from engine.retrieval.profiles import (
    PROFILES,
    canonical_json,
    get_profile,
    sha256_file,
    source_state,
    validate_profile_source,
)
from engine.retrieval.search import (
    Catalog,
    CatalogIntegrityError,
    expanded_query_tokens,
    query_tokens,
)
from engine.retrieval.evaluate_v11 import (
    EvaluationNotFrozen,
    evaluation_fingerprint,
    load_protocol,
    validate_frozen_dataset,
)
from engine.retrieval.search_v11 import IntelligentCatalog, query_features


FINGERPRINT = '1' * 64


def declaration(name, kind, module, signature, constants=(), axioms=(), usable=True):
    return {
        'name': name,
        'kind': kind,
        'is_instance': False,
        'is_unsafe': False,
        'is_partial': False,
        'usable': usable,
        'module': module,
        'signature': signature,
        'search_signature': signature,
        'constants': list(constants),
        'axioms': list(axioms),
        'source': {'line': 10, 'column': 0, 'end_line': 11, 'end_column': 1},
    }


class RetrievalTests(unittest.TestCase):
    def test_development_dataset_is_frozen_and_not_independent(self):
        validate_frozen_evaluation_configuration()
        dataset = load_development_dataset()
        self.assertEqual(12, len(dataset['queries']))
        self.assertFalse(dataset['independent_evaluation'])
        self.assertEqual('development-only', dataset['dataset_role'])
        self.assertEqual('closed', FROZEN_EVALUATION_CONFIG['ranking_tuning_status'])
        self.assertEqual(
            'provisional-baseline', FROZEN_EVALUATION_CONFIG['mode_roles']['name']
        )
        self.assertEqual(
            'experimental-alternative',
            FROZEN_EVALUATION_CONFIG['mode_roles']['combined'],
        )
        self.assertEqual(64, len(FROZEN_EVALUATION_CONFIG_SHA256))
        self.assertEqual(
            RANKING_IMPLEMENTATION_SHA256,
            hashlib.sha256(RANKING_IMPLEMENTATION.read_bytes()).hexdigest(),
        )
        fixture = ROOT / 'engine' / 'tests' / 'fixtures' / 'retrieval_development.json'
        self.assertEqual(DEVELOPMENT_DATASET_SHA256, hashlib.sha256(fixture.read_bytes()).hexdigest())

    def test_profiles_are_separate_and_sources_match_frozen_configuration(self):
        upstream = get_profile('pilot-upstream')
        project = get_profile('pilot-project')
        self.assertNotEqual(upstream.source_path, project.source_path)
        self.assertNotEqual(upstream.catalog_root, project.catalog_root)
        self.assertNotIn('Problems.BirchSwinnertonDyer.Millennium', upstream.imports)
        self.assertIn('Problems.BirchSwinnertonDyer.Millennium', project.imports)
        for profile in PROFILES.values():
            validate_profile_source(profile)

    def test_query_tokenization_is_deterministic(self):
        query = 'Local polynomial over a p-adic residue_field'
        expected = ('local', 'polynomial', 'p', 'adic', 'residue', 'field')
        self.assertEqual(expected, query_tokens(query))
        self.assertEqual(expected, query_tokens(query))
        self.assertIn('padic', expanded_query_tokens(query))
        self.assertIn('card', expanded_query_tokens('finite cardinality equivalence'))
        self.assertIn('equiv', expanded_query_tokens('finite cardinality equivalence'))

    def test_v11_normalizes_symbols_and_freezes_claims_until_new_dataset_exists(self):
        features = query_features('WeierstrassCurve map_Δ from ℤ to ℚ')
        self.assertIn('delta', features.tokens)
        self.assertIn('discriminant', features.tokens)
        self.assertIn('integer', features.tokens)
        self.assertIn('rational', features.tokens)
        protocol = load_protocol()
        self.assertEqual('awaiting_frozen_dataset', protocol['dataset_requirements']['status'])
        self.assertIsNone(protocol['dataset_requirements']['dataset_sha256'])
        self.assertEqual(
            hashlib.sha256((ROOT / 'engine' / 'retrieval' / 'search_v11.py').read_bytes()).hexdigest(),
            protocol['ranking_implementation_sha256'],
        )
        self.assertEqual(64, len(evaluation_fingerprint()))
        with self.assertRaisesRegex(EvaluationNotFrozen, 'not yet supplied'):
            validate_frozen_dataset(ROOT / 'engine' / 'tests' / 'fixtures' / 'retrieval_development.json')

    def test_extraction_rejects_unauthorized_usable_declaration(self):
        profile = get_profile('pilot-upstream')
        metadata = {
            'schema_version': 1,
            'profile': profile.name,
            'allowed_module_prefixes': list(profile.allowed_module_prefixes),
            'loaded_modules': list(profile.imports) + ['Unapproved.Module'],
        }
        unapproved = declaration(
            'Unapproved.result', 'theorem', 'Unapproved.Module', 'True'
        )
        with self.assertRaisesRegex(CatalogBuildError, 'unauthorized declaration module'):
            _validate_extraction(profile, metadata, [unapproved])

    def _make_catalog(self, root):
        profile = get_profile('pilot-upstream')
        metadata = {
            'schema_version': 1,
            'profile': profile.name,
            'allowed_module_prefixes': list(profile.allowed_module_prefixes),
            'loaded_modules': list(profile.imports),
        }
        declarations = [
            declaration(
                'WeierstrassCurve.localPolynomial',
                'definition',
                'Mathlib.AlgebraicGeometry.EllipticCurve.LFunction',
                'WeierstrassCurve K → Polynomial Int',
                ('WeierstrassCurve.HasGoodReduction', 'Nat.card'),
            ),
            declaration(
                'WeierstrassCurve.hasGoodReduction_iff_isElliptic_reduction',
                'theorem',
                'Mathlib.AlgebraicGeometry.EllipticCurve.Reduction',
                'HasGoodReduction R W ↔ IsElliptic (reduction R W)',
                ('WeierstrassCurve.reduction',),
            ),
            declaration(
                'WeierstrassCurve.unsafeCandidate',
                'theorem',
                'Mathlib.AlgebraicGeometry.EllipticCurve.LFunction',
                'Polynomial Int',
                axioms=('sorryAx',),
                usable=False,
            ),
        ]
        profile_root = root / profile.name
        catalog_root = profile_root / FINGERPRINT
        catalog_root.mkdir(parents=True)
        database_path = catalog_root / 'catalog.sqlite3'
        create_database(database_path, profile, FINGERPRINT, declarations, metadata)
        _, state_hash = source_state(profile)
        manifest = {
            'schema_version': 1,
            'profile': profile.name,
            'fingerprint': FINGERPRINT,
            'source_state_sha256': state_hash,
            'database_sha256': sha256_file(database_path),
            'database_bytes': database_path.stat().st_size,
            'declaration_count': len(declarations),
            'usable_declaration_count': 2,
            'build': {},
        }
        manifest_path = catalog_root / 'manifest.json'
        manifest_path.write_text(canonical_json(manifest) + '\n', encoding='utf-8')
        current = {
            'fingerprint': FINGERPRINT,
            'manifest_sha256': sha256_file(manifest_path),
        }
        (profile_root / 'CURRENT').write_text(
            canonical_json(current) + '\n', encoding='utf-8'
        )
        return database_path

    def test_search_is_deterministic_and_filters_unusable_declarations(self):
        with tempfile.TemporaryDirectory() as directory:
            catalog_root = Path(directory)
            with patch('engine.retrieval.profiles.CATALOG_ROOT', catalog_root):
                self._make_catalog(catalog_root)
                with Catalog('pilot-upstream') as catalog:
                    first = catalog.search('local polynomial', mode='combined')
                    second = catalog.search('local polynomial', mode='combined')
                    baseline = catalog.search('local polynomial', mode='name')
                    no_matches = catalog.search('xyzzynonexistenttoken', mode='combined')
            self.assertEqual(first, second)
            self.assertEqual('WeierstrassCurve.localPolynomial', first['results'][0]['name'])
            self.assertNotIn(
                'WeierstrassCurve.unsafeCandidate',
                [item['name'] for item in first['results']],
            )
            self.assertEqual('matches', baseline['status'])
            self.assertEqual('not_assessed', first['existence_conclusion'])
            self.assertEqual('no_matches', no_matches['status'])
            self.assertEqual('not_assessed', no_matches['existence_conclusion'])

    def test_v11_search_is_deterministic_and_reports_dependency_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            catalog_root = Path(directory)
            with patch('engine.retrieval.profiles.CATALOG_ROOT', catalog_root):
                self._make_catalog(catalog_root)
                with IntelligentCatalog('pilot-upstream') as catalog:
                    first = catalog.search('finite point cardinality local polynomial')
                    second = catalog.search('finite point cardinality local polynomial')
                    baseline = catalog.search('local polynomial', mode='name')
            self.assertEqual(first, second)
            self.assertEqual('intelligent', first['mode'])
            self.assertEqual('WeierstrassCurve.localPolynomial', first['results'][0]['name'])
            self.assertIn(
                'Nat.card',
                first['results'][0]['matched_dependency_constants'],
            )
            self.assertEqual('name', baseline['mode'])

    def test_tampered_database_and_stale_catalog_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            catalog_root = Path(directory)
            with patch('engine.retrieval.profiles.CATALOG_ROOT', catalog_root):
                database_path = self._make_catalog(catalog_root)
                database_path.write_bytes(database_path.read_bytes() + b'tamper')
                with self.assertRaisesRegex(CatalogIntegrityError, 'database was modified'):
                    Catalog('pilot-upstream')
        with tempfile.TemporaryDirectory() as directory:
            catalog_root = Path(directory)
            with patch('engine.retrieval.profiles.CATALOG_ROOT', catalog_root):
                self._make_catalog(catalog_root)
                with patch(
                    'engine.retrieval.search.source_state',
                    return_value=({}, '0' * 64),
                ):
                    with self.assertRaisesRegex(CatalogIntegrityError, 'stale'):
                        Catalog('pilot-upstream')


if __name__ == '__main__':
    unittest.main()
