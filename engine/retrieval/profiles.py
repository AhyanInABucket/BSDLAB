from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[2]
CATALOG_ROOT = ROOT / '.bsd-lab' / 'catalogs'
EXTRACTOR_MODULE = 'BSDLab.Retrieval.Extract'
EXTRACTOR_PATH = ROOT / 'BSDLab' / 'Retrieval' / 'Extract.lean'


@dataclass(frozen=True)
class ImportProfile:
    name: str
    module: str
    source_path: Path
    imports: tuple[str, ...]
    allowed_module_prefixes: tuple[str, ...]
    project_source_roots: tuple[Path, ...] = ()

    @property
    def catalog_root(self):
        return CATALOG_ROOT / self.name


COMMON_IMPORTS = (
    'Mathlib.Algebra.Field.ZMod',
    'Mathlib.Data.Finset.Card',
    'Mathlib.Data.Fintype.Card',
    'Mathlib.SetTheory.Cardinal.Finite',
    'Mathlib.AlgebraicGeometry.EllipticCurve.LFunction',
    'Mathlib.NumberTheory.Padics.RingHoms',
)

COMMON_PREFIXES = (
    'Mathlib.Algebra.Field.ZMod',
    'Mathlib.Data.Finset',
    'Mathlib.Data.Fintype',
    'Mathlib.Data.ZMod',
    'Mathlib.SetTheory.Cardinal',
    'Mathlib.AlgebraicGeometry.EllipticCurve',
    'Mathlib.NumberTheory.Padics',
    'Mathlib.RingTheory.LocalRing.ResidueField',
)

PROFILES = {
    'pilot-upstream': ImportProfile(
        name='pilot-upstream',
        module='BSDLab.Retrieval.Profiles.PilotUpstream',
        source_path=ROOT / 'BSDLab' / 'Retrieval' / 'Profiles' / 'PilotUpstream.lean',
        imports=COMMON_IMPORTS,
        allowed_module_prefixes=COMMON_PREFIXES,
    ),
    'pilot-project': ImportProfile(
        name='pilot-project',
        module='BSDLab.Retrieval.Profiles.PilotProject',
        source_path=ROOT / 'BSDLab' / 'Retrieval' / 'Profiles' / 'PilotProject.lean',
        imports=COMMON_IMPORTS + ('Problems.BirchSwinnertonDyer.Millennium',),
        allowed_module_prefixes=COMMON_PREFIXES + ('Problems.BirchSwinnertonDyer',),
        project_source_roots=(ROOT / 'Problems' / 'BirchSwinnertonDyer',),
    ),
}


def get_profile(name):
    try:
        return PROFILES[name]
    except KeyError as error:
        raise ValueError(f'unknown retrieval profile: {name}') from error


def sha256_bytes(content):
    return hashlib.sha256(content).hexdigest()


def sha256_file(path):
    return sha256_bytes(path.read_bytes())


def canonical_json(payload):
    return json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def _command_output(command):
    result = subprocess.run(
        command,
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result.stdout.strip()


def _mathlib_identity():
    manifest = json.loads((ROOT / 'lake-manifest.json').read_text(encoding='utf-8'))
    package = next(item for item in manifest['packages'] if item['name'] == 'mathlib')
    mathlib_root = ROOT / '.lake' / 'packages' / 'mathlib'
    head = _command_output(['git', '-C', str(mathlib_root), 'rev-parse', 'HEAD'])
    dirty = _command_output(
        ['git', '-C', str(mathlib_root), 'status', '--porcelain', '--untracked-files=no']
    )
    if head != package['rev']:
        raise RuntimeError(
            f"Mathlib checkout {head} does not match pinned revision {package['rev']}"
        )
    if dirty:
        raise RuntimeError('pinned Mathlib checkout has tracked modifications')
    return {
        'manifest_revision': package['rev'],
        'input_revision': package['inputRev'],
        'checkout_revision': head,
        'tracked_worktree_clean': True,
    }


def _tree_hash(root):
    digest = hashlib.sha256()
    for path in sorted(root.rglob('*.lean')):
        digest.update(path.relative_to(ROOT).as_posix().encode('utf-8'))
        digest.update(b'\0')
        digest.update(path.read_bytes())
        digest.update(b'\0')
    return digest.hexdigest()


def validate_profile_source(profile):
    lines = profile.source_path.read_text(encoding='utf-8').splitlines()
    actual_imports = tuple(
        line.removeprefix('import ').strip()
        for line in lines
        if line.startswith('import ')
    )
    expected_imports = profile.imports + (EXTRACTOR_MODULE,)
    if actual_imports != expected_imports:
        raise RuntimeError(
            f'{profile.name} imports changed: expected {expected_imports}, got {actual_imports}'
        )
    export_lines = [line for line in lines if line.startswith('#bsdlab_export ')]
    expected_export = (
        f'#bsdlab_export "{profile.name}" '
        f'"{",".join(profile.allowed_module_prefixes)}"'
    )
    if export_lines != [expected_export]:
        raise RuntimeError(f'{profile.name} export declaration changed')


def source_state(profile):
    validate_profile_source(profile)
    project_trees = {
        path.relative_to(ROOT).as_posix(): _tree_hash(path)
        for path in profile.project_source_roots
    }
    payload = {
        'schema_version': 1,
        'profile': profile.name,
        'module': profile.module,
        'imports': profile.imports,
        'allowed_module_prefixes': profile.allowed_module_prefixes,
        'profile_source_sha256': sha256_file(profile.source_path),
        'extractor_source_sha256': sha256_file(EXTRACTOR_PATH),
        'lakefile_sha256': sha256_file(ROOT / 'lakefile.toml'),
        'lake_manifest_sha256': sha256_file(ROOT / 'lake-manifest.json'),
        'lean_toolchain_sha256': sha256_file(ROOT / 'lean-toolchain'),
        'mathlib': _mathlib_identity(),
        'project_source_trees': project_trees,
    }
    return payload, sha256_bytes(canonical_json(payload).encode('utf-8'))


def module_is_allowed(profile, module_name):
    return any(
        module_name == module_prefix or module_name.startswith(module_prefix + '.')
        for module_prefix in profile.allowed_module_prefixes
    )
