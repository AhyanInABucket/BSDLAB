"""V1.1 theorem retrieval layered over the immutable B1 catalog.

The B1 implementation in ``search.py`` remains the comparison baseline. This
module changes neither catalog contents nor declaration usability. It only
selects and ranks authorized, usable rows from an already verified catalog.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import json
import math
import re
import unicodedata

from .search import Catalog, STOPWORDS


RETRIEVAL_VERSION = 'v1.1-symbol-signature-dependencies'
DEFAULT_CANDIDATE_LIMIT = 4000
MAX_DEPENDENCIES_PER_RESULT = 64
MAX_FEATURE_CACHE_ROWS = 2048

SYMBOL_NAMES = {
    'Δ': ('delta', 'discriminant'),
    'δ': ('delta',),
    'ℚ': ('rational', 'rat'),
    'ℤ': ('integer', 'int'),
    'ℕ': ('natural', 'nat'),
    'ℝ': ('real',),
    'ℂ': ('complex',),
    '𝔽': ('finitefield', 'fintype'),
    '↔': ('iff',),
    '→': ('function', 'map'),
    '≤': ('le', 'less', 'equal'),
    '≥': ('ge', 'greater', 'equal'),
    '∑': ('sum',),
    '∏': ('product',),
}

TERM_ALIASES = {
    'bijective': ('bijection', 'equiv'),
    'cardinality': ('card', 'natcard'),
    'coefficient': ('coeff',),
    'count': ('card', 'natcard'),
    'curve': ('weierstrasscurve', 'ellipticcurve'),
    'discriminant': ('delta', 'discr'),
    'embedding': ('embed', 'map'),
    'equal': ('eq',),
    'equivalence': ('equiv', 'congr'),
    'finitefield': ('fintype', 'zmod'),
    'homomorphism': ('hom', 'map'),
    'injective': ('injection', 'inj'),
    'integer': ('int',),
    'inverse': ('inv',),
    'minimality': ('minimal', 'isminimal'),
    'multiplicative': ('mul',),
    'nonsingular': ('nonsingularity',),
    'pointcount': ('card', 'natcard', 'point'),
    'rational': ('rat',),
    'reduction': ('reduce',),
    'residue': ('residuefield',),
    'square': ('sq', 'powtwo'),
    'torsion': ('twotorsion',),
    'valuation': ('val',),
}

SUBSCRIPT_TRANSLATION = str.maketrans('₀₁₂₃₄₅₆₇₈₉', '0123456789')


@dataclass(frozen=True)
class QueryFeatures:
    original: str
    tokens: tuple[str, ...]
    primary_tokens: tuple[str, ...]
    identifier_tokens: tuple[str, ...]


def _identifier_parts(text):
    text = text.translate(SUBSCRIPT_TRANSLATION)
    text = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', ' ', text)
    text = re.sub(r'(?<=[A-Z])(?=[A-Z][a-z])', ' ', text)
    text = text.replace('.', ' ').replace('_', ' ').replace('-', ' ')
    return re.findall(r'[^\W_]+', text, flags=re.UNICODE)


def _stem(token):
    if len(token) > 6 and token.endswith('ies'):
        return token[:-3] + 'y'
    for suffix in ('ments', 'ment', 'ations', 'ation', 'ities', 'ity', 'ing', 'ed'):
        if len(token) > len(suffix) + 3 and token.endswith(suffix):
            return token[:-len(suffix)]
    if len(token) > 4 and token.endswith('s') and not token.endswith('ss'):
        return token[:-1]
    return token


def query_features(text):
    if not isinstance(text, str):
        raise TypeError('retrieval query must be text')
    normalized = unicodedata.normalize('NFKC', text).translate(SUBSCRIPT_TRANSLATION)
    symbol_tokens = []
    for symbol, names in SYMBOL_NAMES.items():
        if symbol in text:
            symbol_tokens.extend(names)
    raw_parts = _identifier_parts(normalized)
    primary = []
    for part in raw_parts:
        token = part.casefold()
        if token and token not in STOPWORDS:
            primary.append(_stem(token))
    joined = ''.join(primary)
    identifier_tokens = []
    for fragment in re.findall(r'[A-Za-z][A-Za-z0-9_.]*', text):
        parts = [_stem(item.casefold()) for item in _identifier_parts(fragment)]
        if len(parts) > 1:
            identifier_tokens.extend(parts)
            identifier_tokens.append(''.join(parts))
    expanded = list(primary) + symbol_tokens + identifier_tokens
    for token in tuple(expanded):
        expanded.extend(TERM_ALIASES.get(token, ()))
    if joined:
        expanded.append(joined)
    tokens = tuple(dict.fromkeys(
        token for token in expanded
        if len(token) >= 2 and token not in STOPWORDS
    ))
    return QueryFeatures(
        original=text,
        tokens=tokens,
        primary_tokens=tuple(dict.fromkeys(primary)),
        identifier_tokens=tuple(dict.fromkeys(identifier_tokens)),
    )


def field_tokens(text):
    if not text:
        return frozenset()
    normalized = unicodedata.normalize('NFKC', text).translate(SUBSCRIPT_TRANSLATION)
    parts = [_stem(part.casefold()) for part in _identifier_parts(normalized)]
    combined = []
    for fragment in re.split(r'[\s,(){}\[\]:]+', normalized):
        subparts = [_stem(part.casefold()) for part in _identifier_parts(fragment)]
        if len(subparts) > 1:
            combined.append(''.join(subparts))
    symbol_names = []
    for symbol, names in SYMBOL_NAMES.items():
        if symbol in text:
            symbol_names.extend(names)
    return frozenset(parts + combined + symbol_names)


def _tokens_match(query_token, field_token):
    if query_token == field_token:
        return 1.0
    if len(query_token) < 4 or len(field_token) < 4:
        return 0.0
    if query_token.startswith(field_token) or field_token.startswith(query_token):
        return 0.6
    return 0.0


def _coverage_score(query_tokens, values, weight, allow_prefix=True):
    if not query_tokens or not values:
        return 0.0, 0
    score = 0.0
    matched = 0
    for token in query_tokens:
        if token in values:
            similarity = 1.0
        elif allow_prefix:
            similarity = max((_tokens_match(token, value) for value in values), default=0.0)
        else:
            similarity = 0.0
        if similarity:
            matched += 1
            score += weight * similarity
    return score, matched


class IntelligentCatalog(Catalog):
    """Read-only V1.1 ranking over an integrity-checked B1 catalog."""

    def __init__(self, profile_name, feature_cache_rows=MAX_FEATURE_CACHE_ROWS):
        if not 0 <= feature_cache_rows <= MAX_FEATURE_CACHE_ROWS:
            raise ValueError('feature cache exceeds the reviewed memory bound')
        super().__init__(profile_name)
        self.feature_cache_rows = feature_cache_rows
        self._feature_cache = OrderedDict()

    def _row_features(self, row):
        key = row['declaration_id']
        cached = self._feature_cache.get(key)
        if cached is not None:
            self._feature_cache.move_to_end(key)
            return cached
        constants = tuple(json.loads(row['constants_json']))
        constant_tokens = set()
        for constant in constants:
            constant_tokens.update(field_tokens(constant))
        features = (
            field_tokens(row['name']),
            field_tokens(row['name'].rsplit('.', 1)[-1]),
            field_tokens(row['search_signature']),
            field_tokens(row['module']),
            constants,
            frozenset(constant_tokens),
        )
        if self.feature_cache_rows:
            self._feature_cache[key] = features
            if len(self._feature_cache) > self.feature_cache_rows:
                self._feature_cache.popitem(last=False)
        return features

    def _candidate_row_ids(self, features, candidate_limit):
        if not features.tokens:
            return ()
        row_ids = set()
        per_query_limit = max(100, min(candidate_limit, 800))
        tokens = features.tokens[:16]
        escaped = [token.replace('"', '""') for token in tokens]
        queries = [
            ' OR '.join(f'name_tokens:"{token}"*' for token in escaped),
            ' OR '.join(f'name:"{token}"*' for token in escaped),
            ' OR '.join(f'"{token}"*' for token in escaped),
        ]
        for token in escaped[:10]:
            queries.append(
                f'name_tokens:"{token}"* OR name:"{token}"* OR constants:"{token}"*'
            )
        for fts_query in queries:
            if not fts_query or len(row_ids) >= candidate_limit:
                break
            rows = self.connection.execute(
                """
                SELECT declarations.row_id
                FROM declarations_fts
                JOIN declarations ON declarations.row_id = declarations_fts.rowid
                WHERE declarations_fts MATCH ? AND declarations.usable = 1
                ORDER BY declarations.row_id
                LIMIT ?
                """,
                (fts_query, per_query_limit),
            )
            row_ids.update(row[0] for row in rows)
        return tuple(sorted(row_ids)[:candidate_limit])

    def _candidate_rows(self, row_ids):
        rows = []
        for offset in range(0, len(row_ids), 500):
            chunk = row_ids[offset:offset + 500]
            placeholders = ','.join('?' for _ in chunk)
            rows.extend(self.connection.execute(
                f"""
                SELECT declaration_id, name, kind, is_instance, module, signature,
                       search_signature, signature_sha256, axioms_json, source_json,
                       constants_json
                FROM declarations
                WHERE usable = 1 AND row_id IN ({placeholders})
                """,
                chunk,
            ).fetchall())
        return rows

    def _score_v11(self, row, features):
        (
            name_tokens,
            leaf_tokens,
            signature_tokens,
            module_tokens,
            constants,
            constant_tokens,
        ) = self._row_features(row)

        name_score, name_matches = _coverage_score(features.tokens, name_tokens, 130)
        leaf_score, leaf_matches = _coverage_score(features.tokens, leaf_tokens, 95)
        signature_score, signature_matches = _coverage_score(
            features.primary_tokens, signature_tokens, 20, allow_prefix=False
        )
        constant_score, constant_matches = _coverage_score(
            features.tokens, constant_tokens, 34, allow_prefix=False
        )
        module_score, _ = _coverage_score(features.primary_tokens, module_tokens, 4)

        primary_count = max(1, len(features.primary_tokens))
        coverage = max(name_matches, leaf_matches, signature_matches, constant_matches)
        coverage_bonus = 90 * (coverage / primary_count)
        leaf_complete = bool(leaf_tokens) and all(
            any(_tokens_match(query_token, leaf_token) for query_token in features.tokens)
            for leaf_token in leaf_tokens
        )
        leaf_complete_bonus = 320 / max(1, len(leaf_tokens)) if leaf_complete else 0
        exact_leaf = ''.join(features.primary_tokens) in {
            ''.join(leaf_tokens), row['name'].rsplit('.', 1)[-1].casefold()
        }
        identifier_bonus = 260 if exact_leaf and features.primary_tokens else 0
        kind_bonus = {
            'theorem': 24,
            'definition': 14,
            'opaque': 8,
            'inductive': 5,
            'constructor': 3,
        }.get(row['kind'], 0)
        broad_signature_penalty = 0
        if not name_matches and signature_matches == 1 and len(signature_tokens) > 80:
            broad_signature_penalty = 45 + math.log2(len(signature_tokens))
        score = (
            name_score + leaf_score + signature_score + constant_score + module_score
            + coverage_bonus + leaf_complete_bonus + identifier_bonus + kind_bonus
            - broad_signature_penalty
        )
        return round(score, 6), constants

    def search(self, query, limit=10, mode='intelligent', candidate_limit=DEFAULT_CANDIDATE_LIMIT):
        if mode in {'name', 'combined'}:
            return super().search(query, limit=limit, mode=mode, candidate_limit=candidate_limit)
        if mode != 'intelligent':
            raise ValueError('search mode must be name, combined, or intelligent')
        if limit < 1 or limit > 100:
            raise ValueError('search limit must be between 1 and 100')
        if candidate_limit < limit or candidate_limit > 20000:
            raise ValueError('candidate limit must cover results and not exceed 20000')
        features = query_features(query)
        if not features.tokens:
            return {
                'status': 'no_matches',
                'existence_conclusion': 'not_assessed',
                'query': query,
                'mode': mode,
                'retrieval_version': RETRIEVAL_VERSION,
                'profile': self.profile.name,
                'catalog_fingerprint': self.fingerprint,
                'results': [],
            }
        row_ids = self._candidate_row_ids(features, candidate_limit)
        ranked = []
        for row in self._candidate_rows(row_ids):
            score, constants = self._score_v11(row, features)
            ranked.append((score, row, constants))
        ranked.sort(key=lambda item: (-item[0], item[1]['name'], item[1]['declaration_id']))
        results = []
        for rank, (score, row, constants) in enumerate(ranked[:limit], 1):
            matched_constants = tuple(sorted(
                constant for constant in constants
                if any(
                    _tokens_match(token, constant_token)
                    for token in features.tokens
                    for constant_token in field_tokens(constant)
                )
            ))
            results.append({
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
                'source': None if row['source_json'] is None else json.loads(row['source_json']),
                'matched_dependency_constants': list(matched_constants),
                'dependency_constants': list(constants[:MAX_DEPENDENCIES_PER_RESULT]),
                'dependency_constants_truncated': len(constants) > MAX_DEPENDENCIES_PER_RESULT,
            })
        return {
            'status': 'matches' if results else 'no_matches',
            'existence_conclusion': 'not_assessed',
            'query': query,
            'mode': mode,
            'retrieval_version': RETRIEVAL_VERSION,
            'profile': self.profile.name,
            'catalog_fingerprint': self.fingerprint,
            'query_tokens': list(features.tokens),
            'candidate_count': len(row_ids),
            'results': results,
        }
