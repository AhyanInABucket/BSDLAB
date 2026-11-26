"""BSD Lab trusted demonstration tasks (not novel mathematical results).

Keep existing IDs stable. The orchestrator constructs proof files using only
these fixed theorem statements and explicitly allowed proof tactics.
"""

import hashlib


FROZEN_STATEMENT_HASHES = {
    ('BSD-001', 1): 'ab3a742cbb6347ce9e89c0e7f183d1a6c423b3a91b09b14f8cf804c6cfd01964',
    ('BSD-002', 1): '89b9872663d3d8694cadc0a0a79b37b2b548e4ae2deeb1b8ffe8687311679359',
    ('BSD-003', 1): '6bffb6e07923c1f9fd589d7ffbaaba9ccaee6c679c8cd4cb1dbc356023e4d0e0',
    ('BSD-004', 1): 'cc4d0968d5b7f70b7f0bf64a25427f9152ede53786fd9994f8866539452f8ebe',
    ('BSD-005', 1): 'b9c4cf4c071c3c5ec88a144c64785a2ccc20575ef07427644101174988ee723a',
    ('BSD-006', 1): 'e72a7da67a71305a1c850192537f20c61ff76d7d6146560851f2641e61b6e6f9',
    ('BSD-007', 1): '25ed01d808eb463d750b94af9e2b0d4a764ad558fa8d997595d17469a04c4b84',
    ('BSD-008', 1): '562b4cb7c13a9591684578077b76320b84c1751d1acc37e664864d22d6f0f401',
    ('BSD-009', 1): 'c83e5c9ec70063156a5e911cbfe1092d61e281503af71c087b625d0bf9fe76fa',
    ('BSD-010', 1): '946227809a5a16dffba9f2f39e9e93bdb745164b10a51baf274dfc095d60c3d8',
    ('BSD-011', 1): '7eb5e67e7825201a40675c8d78d6fb9637d71539d8b4f03611e5ca5aa09f8da3',
    ('BSD-012', 1): '7f4ac7a0ee5a3613a07921bfd28300d55ac9d43a55fe19e706e3c3f6ce8f35c0',
    ('BSD-101', 1): '980c2ff3473c145e08f11a0f133ed9714b86d3bfe3cb5e06c9fd1e04b8bec4e1',
    ('BSD-102', 1): '6d85324ef4be288a2a1d3e75945a7626cb390b1d648aa74272414566f6ee19e7',
    ('BSD-103', 1): '6e517dca854788fd04f8ba9437f4bb12c943782cd4d69e96f97ddbd128ff6a52',
    ('BSD-104', 1): '5b73a0c148db00ed887aa02d14cf8f5598b23ff907a4fa8f541ac4fe9fd95723',
    ('BSD-105', 1): 'a9ce4f233452269c44d374da97ae5ba21f4ae4dcc3a0f93eca056e6bbadb6b5d',
    ('BSD-106', 1): '682aab4240de77cd029b50cf9b7c5c675dbfd4e9f5454ca375d826abf339a0d7',
}


def statement_sha256(statement):
    return hashlib.sha256(statement.encode('utf-8')).hexdigest()


def task(number, name, statement, tactics, program, version=1):
    task_id = f'BSD-{number:03d}'
    theorem = f'theorem {name} {statement}'
    digest = statement_sha256(theorem)
    expected = FROZEN_STATEMENT_HASHES.get((task_id, version))
    if expected is None:
        raise ValueError(f'Missing frozen statement hash for {task_id} version {version}.')
    if digest != expected:
        raise ValueError(
            f'Statement changed for {task_id} version {version}; create a new version instead.'
        )
    return {
        'id': task_id,
        'version': version,
        'name': name,
        'statement': theorem,
        'statement_sha256': digest,
        'imports': ('Mathlib',),
        'tactics': tactics,
        'program': program,
    }


def event_matches_task(event, trusted_task):
    if event.get('task') != trusted_task['id']:
        return False
    event_version = event.get('task_version')
    event_hash = event.get('statement_sha256')
    if event_version is None and event_hash is None:
        key = (trusted_task['id'], trusted_task['version'])
        return trusted_task['version'] == 1 and FROZEN_STATEMENT_HASHES.get(key) == trusted_task['statement_sha256']
    return event_version == trusted_task['version'] and event_hash == trusted_task['statement_sha256']


def validate_tasks(tasks):
    ids = [item['id'] for item in tasks]
    names = [item['name'] for item in tasks]
    versions = [(item['id'], item['version']) for item in tasks]
    if len(ids) != len(set(ids)):
        raise ValueError('Current task IDs must be unique.')
    if len(names) != len(set(names)):
        raise ValueError('Current task names must be unique.')
    if len(versions) != len(set(versions)):
        raise ValueError('Task ID/version pairs must be unique.')
    for item in tasks:
        if not item['statement'].startswith(f"theorem {item['name']} "):
            raise ValueError(f"Statement name mismatch for {item['id']}.")
        if statement_sha256(item['statement']) != item['statement_sha256']:
            raise ValueError(f"Statement hash mismatch for {item['id']}.")
        if FROZEN_STATEMENT_HASHES.get((item['id'], item['version'])) != item['statement_sha256']:
            raise ValueError(f"Frozen statement mismatch for {item['id']}.")
        if not item['tactics'] or len(set(item['tactics'])) != len(item['tactics']):
            raise ValueError(f"Task {item['id']} needs unique approved tactics.")


TASKS = [
    task(1, 'point_symmetry',
         '(x y : ℚ) (h : y^2 = x^3 - 23) :\n    (-y)^2 = x^3 - 23',
         ['simp', 'ring', 'simpa only [neg_sq] using h'], 'Rational points'),
    task(2, 'discriminant_identity',
         '(a b : ℚ) :\n    -16 * (4*a^3 + 27*b^2) = -64*a^3 - 432*b^2',
         ['simp', 'norm_num', 'ring'], 'Discriminants'),
    task(3, 'general_point_symmetry',
         '(a b x y : ℚ) (h : y^2 = x^3 + a*x + b) :\n    (-y)^2 = x^3 + a*x + b',
         ['ring', 'simpa only [neg_sq] using h', 'nlinarith [h]'], 'Rational points'),
    task(4, 'scaled_point',
         '(a b x y u : ℚ) (h : y^2 = x^3 + a*x + b) :\n    (u^3*y)^2 = (u^2*x)^3 + (u^4*a)*(u^2*x) + u^6*b',
         ['ring', 'linear_combination u^6 * h', 'nlinarith [congrArg (fun t : ℚ => u^6 * t) h]'], 'Rational points'),
    task(5, 'scaled_discriminant',
         '(a b u : ℚ) :\n    -16 * (4*(u^4*a)^3 + 27*(u^6*b)^2) = u^12 * (-16*(4*a^3+27*b^2))',
         ['simp', 'ring', 'ring_nf'], 'Discriminants'),
    task(6, 'cubic_tangent_factor',
         '(a x t : ℚ) :\n    (x+t)^3 + a*(x+t) - (x^3+a*x) - (3*x^2+a)*t = t^2*(3*x+t)',
         ['simp', 'ring', 'ring_nf'], 'Rational points'),
    task(7, 'weierstrass_b_identity',
         '(W : WeierstrassCurve ℚ) :\n    4*W.b₈ = W.b₂*W.b₆ - W.b₄^2',
         ['ring', 'exact W.b_relation', 'exact WeierstrassCurve.b_relation W'], 'Mathlib invariants'),
    task(8, 'weierstrass_c_identity',
         '(W : WeierstrassCurve ℚ) :\n    1728*W.Δ = W.c₄^3 - W.c₆^2',
         ['ring', 'exact W.c_relation', 'exact WeierstrassCurve.c_relation W'], 'Mathlib invariants'),
    task(9, 'weierstrass_discriminant_map',
         '(W : WeierstrassCurve ℤ) (f : ℤ →+* ℚ) :\n    (W.map f).Δ = f W.Δ',
         ['simp', 'exact W.map_Δ f', 'exact WeierstrassCurve.map_Δ W f'], 'Mathlib invariants'),
    task(10, 'weierstrass_b2_map',
         '(W : WeierstrassCurve ℤ) (f : ℤ →+* ℚ) :\n    (W.map f).b₂ = f W.b₂',
         ['ring', 'simp', 'exact W.map_b₂ f'], 'Mathlib invariants'),
    task(11, 'finite_field_discriminant',
         ':\n    (-16 : ZMod 5) * (4 * (-1)^3 + 27 * 0^2) ≠ 0',
         ['ring', 'norm_num', 'decide'], 'Finite fields'),
    task(12, 'affine_point_count_mod_five',
         ':\n    ((Finset.univ : Finset (ZMod 5 × ZMod 5)).filter\n      (fun p => p.2^2 = p.1^3 - p.1)).card = 7',
         ['simp', 'norm_num', 'decide'], 'Finite fields'),
]


TASKS.extend([
    task(
        101, 'finite_points_mod_five_a',
        ':\n    ((Finset.univ : Finset (ZMod 5 × ZMod 5)).filter'
        '\n      (fun p => p.2^2 = p.1^3 + p.1 + 1)).card = 8',
        ['simp', 'norm_num', 'decide'],
        'Finite fields'
    ),
    task(
        102, 'finite_points_mod_seven_a',
        ':\n    ((Finset.univ : Finset (ZMod 7 × ZMod 7)).filter'
        '\n      (fun p => p.2^2 = p.1^3 - p.1)).card = 7',
        ['simp', 'norm_num', 'decide'],
        'Finite fields'
    ),
    task(
        103, 'finite_points_mod_seven_b',
        ':\n    ((Finset.univ : Finset (ZMod 7 × ZMod 7)).filter'
        '\n      (fun p => p.2^2 = p.1^3 + p.1 + 1)).card = 4',
        ['simp', 'norm_num', 'decide'],
        'Finite fields'
    ),
    task(
        104, 'discriminant_nonzero_scaling',
        '(u d : ℚ) (hu : u ≠ 0) (hd : d ≠ 0) :'
        '\n    u^12 * d ≠ 0',
        ['simp [hu, hd]',
         'exact mul_ne_zero (pow_ne_zero 12 hu) hd'],
        'Discriminants'
    ),
    task(
        105, 'cubic_secant_identity',
        '(a x z : ℚ) :'
        '\n    (x^3 + a*x) - (z^3 + a*z) ='
        ' (x-z)*(x^2+x*z+z^2+a)',
        ['simp', 'ring', 'ring_nf'],
        'Rational points'
    ),
    task(
        106, 'finite_points_mod_five_b',
        ':\n    ((Finset.univ : Finset (ZMod 5 × ZMod 5)).filter'
        '\n      (fun p => p.2^2 = p.1^3 + 1)).card = 5',
        ['simp', 'norm_num', 'decide'],
        'Finite fields'
    ),
])

validate_tasks(TASKS)


if __name__ == '__main__':
    validate_tasks(TASKS)
    for t in TASKS:
        print(
            f"{t['id']}@{t['version']} | {t['program']} | {t['name']} | "
            f"{t['statement_sha256'][:12]}"
        )
    print(f'Loaded {len(TASKS)} demonstration tasks. Lean verification is still required.')
