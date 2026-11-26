from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from .catalog import ALLOWED_AXIOMS, SCHEMA_VERSION
from .profiles import (
    canonical_json,
    get_profile,
    module_is_allowed,
    sha256_bytes,
    sha256_file,
    source_state,
)


STOPWORDS = {
    'a', 'an', 'and', 'as', 'at', 'be', 'between', 'by', 'for', 'from', 'if',
    'in', 'is', 'it', 'of', 'on', 'or', 'over', 'the', 'then', 'to', 'using',
    'with',
}

TOKEN_ALIASES = {
    'cardinality': ('card',),
    'counts': ('count',),
    'cubed': ('cube',),
    'equivalence': ('equiv', 'congr'),
    'equals': ('equal',),
    'filtered': ('filter',),
    'isomorphic': ('equiv',),
    'nonsingularity': ('nonsingular',),
    'points': ('point',),
    'reduced': ('reduction',),
    'solutions': ('solution',),
    'squared': ('square',),
    'types': ('type',),
}


class CatalogIntegrityError(RuntimeError):
    pass


def query_tokens(text):
    normalized = unicodedata.normalize('NFKC', text).lower()
    tokens = re.findall(r'[^\W_]+', normalized, flags=re.UNICODE)
    return tuple(dict.fromkeys(token for token in tokens if token not in STOPWORDS))


def expanded_query_tokens(text):
    base_tokens = list(query_tokens(text))
    expanded = list(base_tokens)
    for token in base_tokens:
        expanded.extend(TOKEN_ALIASES.get(token, ()))
    for first, second in zip(base_tokens, base_tokens[1:]):
        if (first, second) == ('p', 'adic'):
            expanded.append('padic')
        elif (first, second) == ('finite', 'set'):
            expanded.append('finset')
        elif (first, second) == ('finite', 'type'):
            expanded.append('fintype')
    return tuple(dict.fromkeys(token for token in expanded if len(token) >= 2))


def _field_tokens(text):
    separated = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', ' ', text)
    separated = re.sub(r'(?<=[A-Z])(?=[A-Z][a-z])', ' ', separated)
    return set(query_tokens(separated.replace('.', ' ').replace('_', ' ')))


def _manifest_without_runtime_path(manifest):
    return manifest


class Catalog:
    def __init__(self, profile_name):
        self.profile = get_profile(profile_name)
        current_path = self.profile.catalog_root / 'CURRENT'
        if not current_path.is_file():
            raise CatalogIntegrityError(f'no current catalog for {profile_name}')
        try:
            current = json.loads(current_path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError) as error:
            raise CatalogIntegrityError('invalid catalog CURRENT pointer') from error
        self.fingerprint = current.get('fingerprint', '')
        if not re.fullmatch(r'[0-9a-f]{64}', self.fingerprint):
            raise CatalogIntegrityError('invalid catalog fingerprint')
        self.catalog_root = self.profile.catalog_root / self.fingerprint
        if self.catalog_root.parent != self.profile.catalog_root:
            raise CatalogIntegrityError('catalog path escaped profile storage')
        manifest_path = self.catalog_root / 'manifest.json'
        database_path = self.catalog_root / 'catalog.sqlite3'
        if not manifest_path.is_file() or not database_path.is_file():
            raise CatalogIntegrityError('catalog files are missing')
        if sha256_file(manifest_path) != current.get('manifest_sha256'):
            raise CatalogIntegrityError('catalog manifest was modified')
        try:
            self.manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        except json.JSONDecodeError as error:
            raise CatalogIntegrityError('catalog manifest is invalid JSON') from error
        self._verify_manifest(database_path)
        uri = f'{database_path.resolve().as_uri()}?mode=ro&immutable=1'
        self.connection = sqlite3.connect(uri, uri=True)
        self.connection.row_factory = sqlite3.Row
        self._verify_database()

    def _verify_manifest(self, database_path):
        manifest = _manifest_without_runtime_path(self.manifest)
        if manifest.get('schema_version') != SCHEMA_VERSION:
            raise CatalogIntegrityError('catalog schema version mismatch')
        if manifest.get('profile') != self.profile.name:
            raise CatalogIntegrityError('catalog profile mismatch')
        if manifest.get('fingerprint') != self.fingerprint:
            raise CatalogIntegrityError('manifest fingerprint mismatch')
        _, expected_state_hash = source_state(self.profile)
        if manifest.get('source_state_sha256') != expected_state_hash:
            raise CatalogIntegrityError('catalog is stale for the current pinned sources')
        if sha256_file(database_path) != manifest.get('database_sha256'):
            raise CatalogIntegrityError('catalog database was modified')

    def _verify_database(self):
        integrity = self.connection.execute('PRAGMA quick_check').fetchone()[0]
        if integrity != 'ok':
            raise CatalogIntegrityError(f'catalog database integrity failed: {integrity}')
        metadata = dict(
            self.connection.execute('SELECT key, value FROM catalog_metadata').fetchall()
        )
        expected = {
            'schema_version': str(SCHEMA_VERSION),
            'profile': self.profile.name,
            'fingerprint': self.fingerprint,
        }
        for key, value in expected.items():
            if metadata.get(key) != value:
                raise CatalogIntegrityError(f'catalog metadata mismatch: {key}')
        rows = self.connection.execute(
            """
            SELECT declaration_id, name, kind, is_unsafe, is_partial, usable, module,
                   signature, signature_sha256, axioms_json
            FROM declarations
            ORDER BY name
            """
        )
        count = 0
        usable_count = 0
        digest = hashlib.sha256()
        for row in rows:
            count += 1
            if not module_is_allowed(self.profile, row['module']):
                raise CatalogIntegrityError(f"unauthorized declaration: {row['name']}")
            signature_hash = sha256_bytes(row['signature'].encode('utf-8'))
            if signature_hash != row['signature_sha256']:
                raise CatalogIntegrityError(f"signature hash mismatch: {row['name']}")
            identity_payload = '\0'.join(
                (
                    self.fingerprint,
                    row['name'],
                    row['module'],
                    row['kind'],
                    signature_hash,
                )
            )
            expected_identity = 'decl_' + sha256_bytes(identity_payload.encode('utf-8'))
            if row['declaration_id'] != expected_identity:
                raise CatalogIntegrityError(f"declaration identity mismatch: {row['name']}")
            axioms = set(json.loads(row['axioms_json']))
            expected_usable = (
                row['kind'] != 'axiom'
                and not row['is_unsafe']
                and not row['is_partial']
                and axioms <= ALLOWED_AXIOMS
            )
            if bool(row['usable']) != expected_usable:
                raise CatalogIntegrityError(f"invalid usable flag: {row['name']}")
            usable_count += int(row['usable'])
            digest.update(row['declaration_id'].encode('utf-8'))
        if count != self.manifest.get('declaration_count'):
            raise CatalogIntegrityError('catalog declaration count mismatch')
        if usable_count != self.manifest.get('usable_declaration_count'):
            raise CatalogIntegrityError('catalog usable count mismatch')

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, exception_type, exception, traceback):
        self.close()

    def _fts_query(self, tokens, mode):
        terms = []
        for token in tokens:
            escaped = token.replace('"', '""')
            if mode == 'name':
                terms.append(f'name_tokens:"{escaped}"*')
                terms.append(f'name:"{escaped}"*')
            else:
                terms.append(f'"{escaped}"*')
        return ' OR '.join(terms)

    def _score(self, row, tokens, mode):
        name_tokens = _field_tokens(row['name'])
        name_score = self._overlap_score(tokens, name_tokens, 240, 80)
        unmatched_name_tokens = sum(
            not any(self._tokens_match(token, name_token) for token in tokens)
            for name_token in name_tokens
        )
        name_score -= 25 * unmatched_name_tokens
        if name_tokens and unmatched_name_tokens == 0:
            name_score += 300 // len(name_tokens)
        if mode == 'name':
            return name_score
        semantic_score = 0
        if mode == 'combined':
            signature_tokens = _field_tokens(row['search_signature'])
            constant_tokens = _field_tokens(row['constants_text'])
            module_tokens = _field_tokens(row['module'])
            semantic_score += self._overlap_score(tokens, signature_tokens, 20, 6)
            semantic_score += self._overlap_score(tokens, constant_tokens, 12, 4)
            semantic_score += self._overlap_score(tokens, module_tokens, 4, 1)
            semantic_score += {
                'theorem': 8,
                'definition': 5,
                'opaque': 4,
                'inductive': 2,
                'constructor': 1,
                'recursor': 1,
                'quotient': 1,
            }.get(row['kind'], 0)
        if name_score > 0:
            return name_score * 10000 + min(semantic_score, 9999)
        return semantic_score

    @staticmethod
    def _overlap_score(tokens, field_tokens, exact_weight, prefix_weight):
        score = 0
        for token in tokens:
            if token in field_tokens:
                score += exact_weight
            elif any(Catalog._tokens_match(token, field_token) for field_token in field_tokens):
                score += prefix_weight
        return score

    @staticmethod
    def _tokens_match(query_token, field_token):
        if query_token == field_token:
            return True
        if len(query_token) < 4 or len(field_token) < 4:
            return False
        return field_token.startswith(query_token) or query_token.startswith(field_token)

    def search(self, query, limit=10, mode='combined', candidate_limit=10000):
        if mode not in {'name', 'combined'}:
            raise ValueError('search mode must be name or combined')
        if limit < 1 or limit > 100:
            raise ValueError('search limit must be between 1 and 100')
        tokens = expanded_query_tokens(query)
        if not tokens:
            return {
                'status': 'no_matches',
                'existence_conclusion': 'not_assessed',
                'query': query,
                'mode': mode,
                'results': [],
            }
        fts_query = self._fts_query(tokens, mode)
        rows = self.connection.execute(
            """
            SELECT declarations.declaration_id, declarations.name, declarations.kind,
                   declarations.is_instance, declarations.module, declarations.signature,
                   declarations.search_signature, declarations.signature_sha256,
                   declarations.axioms_json,
                   declarations.source_json,
                   declarations_fts.constants AS constants_text
            FROM declarations_fts
            JOIN declarations ON declarations.row_id = declarations_fts.rowid
            WHERE declarations_fts MATCH ? AND declarations.usable = 1
            LIMIT ?
            """,
            (fts_query, candidate_limit),
        ).fetchall()
        ranked = sorted(
            ((self._score(row, tokens, mode), row) for row in rows),
            key=lambda item: (-item[0], item[1]['name'], item[1]['declaration_id']),
        )
        results = []
        for rank, (score, row) in enumerate(ranked[:limit], start=1):
            results.append(
                {
                    'rank': rank,
                    'score': score,
                    'declaration_id': row['declaration_id'],
                    'name': row['name'],
                    'kind': row['kind'],
                    'is_instance': bool(row['is_instance']),
                    'module': row['module'],
                    'signature': row['signature'],
                    'signature_sha256': row['signature_sha256'],
                    'axioms': json.loads(row['axioms_json']),
                    'source': (
                        None if row['source_json'] is None else json.loads(row['source_json'])
                    ),
                }
            )
        return {
            'status': 'matches' if results else 'no_matches',
            'existence_conclusion': 'not_assessed',
            'query': query,
            'mode': mode,
            'profile': self.profile.name,
            'catalog_fingerprint': self.fingerprint,
            'results': results,
        }


def main(argv=None):
    parser = argparse.ArgumentParser(description='Search an immutable BSD Lab theorem catalog')
    parser.add_argument('profile', choices=('pilot-upstream', 'pilot-project'))
    parser.add_argument('query')
    parser.add_argument('--mode', choices=('name', 'combined'), default='combined')
    parser.add_argument('--limit', type=int, default=10)
    arguments = parser.parse_args(argv)
    with Catalog(arguments.profile) as catalog:
        result = catalog.search(arguments.query, arguments.limit, arguments.mode)
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))


if __name__ == '__main__':
    main()
