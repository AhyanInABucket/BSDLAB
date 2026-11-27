"""Evaluation gate for V1.1 retrieval.

The protocol is committed before a new held-out dataset is accepted. Until the
protocol contains that dataset's SHA-256, this module deliberately refuses to
produce comparative performance claims.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .profiles import canonical_json, sha256_file


PROTOCOL = Path(__file__).with_name('v11_protocol.json')
RANKING_IMPLEMENTATION = Path(__file__).with_name('search_v11.py')


class EvaluationNotFrozen(RuntimeError):
    pass


def load_protocol():
    protocol = json.loads(PROTOCOL.read_text(encoding='utf-8'))
    if protocol.get('protocol_schema_version') != 1:
        raise EvaluationNotFrozen('unsupported V1.1 evaluation protocol')
    if sha256_file(RANKING_IMPLEMENTATION) != protocol.get('ranking_implementation_sha256'):
        raise EvaluationNotFrozen('V1.1 ranking implementation changed after protocol freeze')
    return protocol


def evaluation_fingerprint():
    protocol = load_protocol()
    payload = {
        'protocol': protocol,
        'protocol_sha256': sha256_file(PROTOCOL),
        'ranking_implementation_sha256': sha256_file(RANKING_IMPLEMENTATION),
    }
    return hashlib.sha256(canonical_json(payload).encode('utf-8')).hexdigest()


def validate_frozen_dataset(path):
    protocol = load_protocol()
    expected = protocol['dataset_requirements']['dataset_sha256']
    if expected is None:
        raise EvaluationNotFrozen(
            'the V1.1 protocol is frozen but its new held-out dataset is not yet supplied'
        )
    path = Path(path)
    if sha256_file(path) != expected:
        raise EvaluationNotFrozen('V1.1 held-out dataset fingerprint mismatch')
    dataset = json.loads(path.read_text(encoding='utf-8'))
    positives = dataset.get('queries', ())
    negatives = dataset.get('negative_queries', ())
    if len(positives) < protocol['dataset_requirements']['minimum_positive_queries']:
        raise EvaluationNotFrozen('too few positive V1.1 evaluation queries')
    if len(negatives) < protocol['dataset_requirements']['minimum_negative_queries']:
        raise EvaluationNotFrozen('too few negative V1.1 evaluation queries')
    return dataset


def main(argv=None):
    parser = argparse.ArgumentParser(description='Inspect the frozen V1.1 retrieval protocol')
    parser.add_argument('--dataset', type=Path)
    arguments = parser.parse_args(argv)
    result = {
        'protocol': load_protocol(),
        'protocol_sha256': sha256_file(PROTOCOL),
        'ranking_implementation_sha256': sha256_file(RANKING_IMPLEMENTATION),
        'evaluation_fingerprint': evaluation_fingerprint(),
        'performance_claims_allowed': False,
    }
    if arguments.dataset:
        validate_frozen_dataset(arguments.dataset)
        result['performance_claims_allowed'] = True
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
