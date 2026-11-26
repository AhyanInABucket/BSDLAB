from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid

from .profiles import (
    ROOT,
    canonical_json,
    get_profile,
    module_is_allowed,
    sha256_bytes,
    sha256_file,
    source_state,
)


SCHEMA_VERSION = 1
ALLOWED_AXIOMS = {'propext', 'Classical.choice', 'Quot.sound'}
DEFAULT_TIMEOUT_SECONDS = 900
DEFAULT_MEMORY_LIMIT_MB = 8192
MINIMUM_FREE_MEMORY_PERCENT = 5


class CatalogBuildError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProcessMetrics:
    returncode: int
    duration_seconds: float
    peak_rss_mb: float
    minimum_free_memory_percent: int | None
    memory_limit_enforced: bool


def _free_memory_percent():
    if sys.platform != 'darwin' or shutil.which('memory_pressure') is None:
        return None
    result = subprocess.run(
        ['memory_pressure', '-Q'],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    for line in result.stdout.splitlines():
        marker = 'System-wide memory free percentage:'
        if marker in line:
            return int(line.split(marker, 1)[1].strip().rstrip('%'))
    return None


def _process_group_rss_mb(process_group_id):
    result = subprocess.run(
        ['ps', '-axo', 'pgid=,rss='],
        check=False,
        capture_output=True,
        text=True,
        timeout=5,
    )
    total_kb = 0
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] == str(process_group_id):
            total_kb += int(fields[1])
    return float(total_kb) / 1024


def run_monitored(command, stdout_path, stderr_path, timeout_seconds, memory_limit_mb):
    initial_free = _free_memory_percent()
    if initial_free is not None and initial_free < MINIMUM_FREE_MEMORY_PERCENT:
        raise CatalogBuildError(
            f'system memory pressure is excessive ({initial_free}% free)'
        )
    limit_supported = shutil.which('ps') is not None
    started = time.monotonic()
    peak_rss_mb = 0.0
    minimum_free = initial_free
    with stdout_path.open('wb') as stdout_file, stderr_path.open('wb') as stderr_file:
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=stdout_file,
            stderr=stderr_file,
            start_new_session=True,
        )
        try:
            next_memory_check = 0.0
            stopped_reason = None
            while process.poll() is None:
                elapsed = time.monotonic() - started
                peak_rss_mb = max(peak_rss_mb, _process_group_rss_mb(process.pid))
                if memory_limit_mb and peak_rss_mb > memory_limit_mb:
                    stopped_reason = (
                        f'process group exceeded {memory_limit_mb} MB RSS '
                        f'({peak_rss_mb:.1f} MB observed)'
                    )
                if elapsed >= next_memory_check:
                    free_memory = _free_memory_percent()
                    if free_memory is not None:
                        minimum_free = (
                            free_memory if minimum_free is None else min(minimum_free, free_memory)
                        )
                        if free_memory < MINIMUM_FREE_MEMORY_PERCENT:
                            stopped_reason = f'memory pressure reached {free_memory}% free'
                    next_memory_check = elapsed + 2.0
                if elapsed > timeout_seconds:
                    stopped_reason = f'timeout after {timeout_seconds}s'
                if stopped_reason:
                    raise CatalogBuildError(stopped_reason)
                time.sleep(0.25)
        except Exception:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
            raise
        returncode = process.wait()
    return ProcessMetrics(
        returncode=returncode,
        duration_seconds=time.monotonic() - started,
        peak_rss_mb=peak_rss_mb,
        minimum_free_memory_percent=minimum_free,
        memory_limit_enforced=bool(limit_supported and memory_limit_mb),
    )


def _parse_extraction(path):
    metadata = None
    declarations = []
    with path.open(encoding='utf-8') as output:
        for line in output:
            if line.startswith('BSDLAB_META\t'):
                if metadata is not None:
                    raise CatalogBuildError('extractor emitted duplicate metadata')
                metadata = json.loads(line.split('\t', 1)[1])
            elif line.startswith('BSDLAB_DECL\t'):
                declarations.append(json.loads(line.split('\t', 1)[1]))
    if metadata is None:
        raise CatalogBuildError('extractor emitted no metadata')
    if not declarations:
        raise CatalogBuildError('extractor emitted no declarations')
    return metadata, declarations


def _validate_extraction(profile, metadata, declarations):
    if metadata.get('schema_version') != SCHEMA_VERSION:
        raise CatalogBuildError('extractor schema version mismatch')
    if metadata.get('profile') != profile.name:
        raise CatalogBuildError('extractor profile mismatch')
    if tuple(metadata.get('allowed_module_prefixes', ())) != profile.allowed_module_prefixes:
        raise CatalogBuildError('extractor module authorization mismatch')
    loaded_modules = set(metadata.get('loaded_modules', ()))
    for required_import in profile.imports:
        if required_import not in loaded_modules:
            raise CatalogBuildError(f'approved import was not loaded: {required_import}')
    names = set()
    for declaration in declarations:
        name = declaration.get('name')
        module_name = declaration.get('module')
        if not name or name in names:
            raise CatalogBuildError(f'duplicate or empty declaration identity: {name!r}')
        names.add(name)
        if module_name not in loaded_modules:
            raise CatalogBuildError(f'declaration module was not imported: {module_name}')
        if not module_is_allowed(profile, module_name):
            raise CatalogBuildError(f'unauthorized declaration module: {module_name}')
        axioms = set(declaration.get('axioms', ()))
        expected_usable = (
            declaration.get('kind') != 'axiom'
            and not declaration.get('is_unsafe')
            and not declaration.get('is_partial')
            and axioms <= ALLOWED_AXIOMS
        )
        if bool(declaration.get('usable')) != expected_usable:
            raise CatalogBuildError(f'inconsistent usability for {name}')


def _declaration_digest(declarations):
    digest = hashlib.sha256()
    for declaration in declarations:
        digest.update(canonical_json(declaration).encode('utf-8'))
        digest.update(b'\n')
    return digest.hexdigest()


def _name_tokens(name):
    output = []
    current = ''
    for character in name.replace('.', ' ').replace('_', ' '):
        if character.isspace():
            if current:
                output.append(current.lower())
                current = ''
        elif character.isupper() and current and not current[-1].isupper():
            output.append(current.lower())
            current = character
        else:
            current += character
    if current:
        output.append(current.lower())
    return ' '.join(output)


def create_database(path, profile, fingerprint, declarations, metadata):
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            """
            PRAGMA journal_mode = DELETE;
            PRAGMA synchronous = FULL;
            PRAGMA foreign_keys = ON;
            CREATE TABLE catalog_metadata (
              key TEXT PRIMARY KEY,
              value TEXT NOT NULL
            ) WITHOUT ROWID;
            CREATE TABLE declarations (
              row_id INTEGER PRIMARY KEY,
              declaration_id TEXT NOT NULL UNIQUE,
              name TEXT NOT NULL UNIQUE,
              kind TEXT NOT NULL,
              is_instance INTEGER NOT NULL CHECK (is_instance IN (0, 1)),
              is_unsafe INTEGER NOT NULL CHECK (is_unsafe IN (0, 1)),
              is_partial INTEGER NOT NULL CHECK (is_partial IN (0, 1)),
              usable INTEGER NOT NULL CHECK (usable IN (0, 1)),
              module TEXT NOT NULL,
              signature TEXT NOT NULL,
              search_signature TEXT NOT NULL,
              signature_sha256 TEXT NOT NULL,
              constants_json TEXT NOT NULL,
              axioms_json TEXT NOT NULL,
              source_json TEXT
            );
            CREATE INDEX declarations_usable_kind ON declarations (usable, kind);
            CREATE INDEX declarations_module ON declarations (module);
            CREATE VIRTUAL TABLE declarations_fts USING fts5(
              declaration_id UNINDEXED,
              name,
              name_tokens,
              signature,
              constants,
              module,
              tokenize = 'unicode61 remove_diacritics 0'
            );
            """
        )
        metadata_rows = {
            'schema_version': str(SCHEMA_VERSION),
            'profile': profile.name,
            'fingerprint': fingerprint,
            'extractor_metadata': canonical_json(metadata),
        }
        connection.executemany(
            'INSERT INTO catalog_metadata(key, value) VALUES (?, ?)',
            sorted(metadata_rows.items()),
        )
        for declaration in declarations:
            signature = declaration['signature']
            search_signature = declaration.get('search_signature', signature)
            signature_hash = sha256_bytes(signature.encode('utf-8'))
            identity_payload = '\0'.join(
                (
                    fingerprint,
                    declaration['name'],
                    declaration['module'],
                    declaration['kind'],
                    signature_hash,
                )
            )
            declaration_id = 'decl_' + sha256_bytes(identity_payload.encode('utf-8'))
            constants_json = canonical_json(declaration['constants'])
            axioms_json = canonical_json(declaration['axioms'])
            source_json = (
                None if declaration['source'] is None else canonical_json(declaration['source'])
            )
            cursor = connection.execute(
                """
                INSERT INTO declarations(
                  declaration_id, name, kind, is_instance, is_unsafe, is_partial, usable,
                  module, signature, search_signature, signature_sha256, constants_json,
                  axioms_json, source_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    declaration_id,
                    declaration['name'],
                    declaration['kind'],
                    int(declaration['is_instance']),
                    int(declaration['is_unsafe']),
                    int(declaration['is_partial']),
                    int(declaration['usable']),
                    declaration['module'],
                    signature,
                    search_signature,
                    signature_hash,
                    constants_json,
                    axioms_json,
                    source_json,
                ),
            )
            connection.execute(
                """
                INSERT INTO declarations_fts(
                  rowid, declaration_id, name, name_tokens, signature, constants, module
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cursor.lastrowid,
                    declaration_id,
                    declaration['name'],
                    _name_tokens(declaration['name']),
                    search_signature,
                    ' '.join(declaration['constants']),
                    declaration['module'],
                ),
            )
        connection.commit()
        integrity = connection.execute('PRAGMA integrity_check').fetchone()[0]
        if integrity != 'ok':
            raise CatalogBuildError(f'catalog integrity check failed: {integrity}')
        connection.execute('PRAGMA optimize')
        connection.commit()
    finally:
        connection.close()


def _tool_versions():
    lean = subprocess.run(
        ['lake', 'env', 'lean', '--version'],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.strip()
    lake = subprocess.run(
        ['lake', '--version'],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.strip()
    return {'lean': lean, 'lake': lake}


def _write_current(profile_root, fingerprint, manifest_hash):
    payload = canonical_json(
        {'fingerprint': fingerprint, 'manifest_sha256': manifest_hash}
    ) + '\n'
    temporary = profile_root / f'.CURRENT-{uuid.uuid4().hex}'
    temporary.write_text(payload, encoding='utf-8')
    os.replace(temporary, profile_root / 'CURRENT')


def build_catalog(profile_name, timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
                  memory_limit_mb=DEFAULT_MEMORY_LIMIT_MB):
    profile = get_profile(profile_name)
    state_payload, state_hash = source_state(profile)
    profile.catalog_root.mkdir(parents=True, exist_ok=True)
    temporary_root = Path(
        tempfile.mkdtemp(prefix='.build-', dir=profile.catalog_root)
    )
    started = time.monotonic()
    try:
        build_targets = ['BSDLab.Retrieval.Extract']
        if profile.name == 'pilot-project':
            build_targets.insert(0, 'Problems.BirchSwinnertonDyer.Millennium')
        build_metrics = []
        for target_index, build_target in enumerate(build_targets):
            build_stdout = temporary_root / f'build-{target_index}.stdout'
            build_stderr = temporary_root / f'build-{target_index}.stderr'
            elapsed = time.monotonic() - started
            remaining_timeout = max(1, timeout_seconds - int(elapsed))
            target_metrics = run_monitored(
                ['lake', 'build', build_target],
                build_stdout,
                build_stderr,
                remaining_timeout,
                memory_limit_mb,
            )
            build_metrics.append(target_metrics)
            if target_metrics.returncode != 0:
                error_text = build_stderr.read_text(
                    encoding='utf-8', errors='replace'
                )[-4000:]
                raise CatalogBuildError(f'profile prerequisite build failed:\n{error_text}')
        extract_stdout = temporary_root / 'extract.stdout'
        extract_stderr = temporary_root / 'extract.stderr'
        elapsed = time.monotonic() - started
        remaining_timeout = max(1, timeout_seconds - int(elapsed))
        extract_metrics = run_monitored(
            ['lake', 'env', 'lean', str(profile.source_path.relative_to(ROOT))],
            extract_stdout,
            extract_stderr,
            remaining_timeout,
            memory_limit_mb,
        )
        if extract_metrics.returncode != 0:
            error_text = extract_stderr.read_text(encoding='utf-8', errors='replace')[-4000:]
            raise CatalogBuildError(f'declaration extraction failed:\n{error_text}')
        metadata, declarations = _parse_extraction(extract_stdout)
        _validate_extraction(profile, metadata, declarations)
        declaration_digest = _declaration_digest(declarations)
        fingerprint_payload = {
            'schema_version': SCHEMA_VERSION,
            'profile': profile.name,
            'source_state_sha256': state_hash,
            'extractor_metadata': metadata,
            'declaration_digest': declaration_digest,
        }
        fingerprint = sha256_bytes(
            canonical_json(fingerprint_payload).encode('utf-8')
        )
        final_root = profile.catalog_root / fingerprint
        if final_root.exists():
            raise CatalogBuildError(
                f'immutable catalog already exists: {final_root}'
            )
        database_path = temporary_root / 'catalog.sqlite3'
        create_database(database_path, profile, fingerprint, declarations, metadata)
        database_hash = sha256_file(database_path)
        duration = time.monotonic() - started
        manifest = {
            'schema_version': SCHEMA_VERSION,
            'profile': profile.name,
            'fingerprint': fingerprint,
            'source_state': state_payload,
            'source_state_sha256': state_hash,
            'declaration_digest': declaration_digest,
            'declaration_count': len(declarations),
            'usable_declaration_count': sum(bool(item['usable']) for item in declarations),
            'database_sha256': database_hash,
            'database_bytes': database_path.stat().st_size,
            'tool_versions': _tool_versions(),
            'build': {
                'total_seconds': duration,
                'prerequisite_seconds': sum(
                    item.duration_seconds for item in build_metrics
                ),
                'extraction_seconds': extract_metrics.duration_seconds,
                'peak_rss_mb': max(
                    [item.peak_rss_mb for item in build_metrics]
                    + [extract_metrics.peak_rss_mb]
                ),
                'memory_limit_mb': memory_limit_mb,
                'memory_limit_enforced': (
                    all(item.memory_limit_enforced for item in build_metrics)
                    and extract_metrics.memory_limit_enforced
                ),
                'minimum_free_memory_percent': min(
                    value for value in (
                        [item.minimum_free_memory_percent for item in build_metrics]
                        + [extract_metrics.minimum_free_memory_percent]
                    ) if value is not None
                ) if any(
                    value is not None for value in (
                        [item.minimum_free_memory_percent for item in build_metrics]
                        + [extract_metrics.minimum_free_memory_percent]
                    )
                ) else None,
                'serial_profile_build': True,
            },
        }
        manifest_payload = canonical_json(manifest) + '\n'
        manifest_path = temporary_root / 'manifest.json'
        manifest_path.write_text(manifest_payload, encoding='utf-8')
        manifest_hash = sha256_file(manifest_path)
        for generated_path in (database_path, manifest_path):
            generated_path.chmod(0o444)
        for build_log in temporary_root.glob('build-*.stdout'):
            build_log.unlink()
        for build_log in temporary_root.glob('build-*.stderr'):
            build_log.unlink()
        extract_stdout.unlink()
        extract_stderr.unlink()
        os.replace(temporary_root, final_root)
        _write_current(profile.catalog_root, fingerprint, manifest_hash)
        return manifest
    except Exception:
        if temporary_root.exists():
            shutil.rmtree(temporary_root)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description='Build an isolated BSD Lab retrieval catalog')
    parser.add_argument('profile', choices=('pilot-upstream', 'pilot-project'))
    parser.add_argument('--timeout', type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument('--memory-mb', type=int, default=DEFAULT_MEMORY_LIMIT_MB)
    arguments = parser.parse_args(argv)
    manifest = build_catalog(arguments.profile, arguments.timeout, arguments.memory_mb)
    print(json.dumps(manifest, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
