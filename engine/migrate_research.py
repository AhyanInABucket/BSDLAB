"""Rehearse the Phase 3 migration without modifying the active database."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from research_store import (
    ORIGINAL_HISTORICAL_EVENT_COUNT,
    ORIGINAL_HISTORICAL_SEQUENCE_SHA256,
    ResearchStore,
    backup_database,
    historical_integrity,
    migrate_database,
    sha256_bytes,
)
from task_library import TASKS


ROOT = Path(__file__).resolve().parent.parent
ACTIVE_DATABASE = ROOT / '.bsd-lab' / 'research.sqlite3'


def file_sha256(path):
    return sha256_bytes(Path(path).read_bytes())


def rehearsal(source, destination, export_path):
    source = Path(source).resolve()
    destination = Path(destination).resolve()
    export_path = Path(export_path).resolve()
    active = ACTIVE_DATABASE.resolve()
    if destination == source or destination == active:
        raise ValueError('rehearsal destination must not be the source or active database')
    if export_path == (ROOT / 'docs' / 'research.json').resolve():
        raise ValueError('rehearsal must not overwrite the active website export')
    destination.parent.mkdir(parents=True, exist_ok=True)
    pre_migration_backup = destination.parent / 'pre-migration.sqlite3'
    restored = destination.parent / 'restored.sqlite3'
    for path in (destination, pre_migration_backup, restored, export_path):
        if path.exists():
            raise FileExistsError(path)
    backup_database(source, pre_migration_backup)
    backup_database(pre_migration_backup, destination)
    first = migrate_database(destination, TASKS)
    first_file_hash = file_sha256(destination)
    first_counts = None
    with ResearchStore(
        ROOT,
        database_path=destination,
        export_path=export_path,
        auto_export=False,
    ) as store:
        first_counts = store.table_counts()
        store.export_public_snapshot()
    before_idempotency_hash = file_sha256(destination)
    second = migrate_database(destination, TASKS)
    second_file_hash = file_sha256(destination)
    with ResearchStore(
        ROOT,
        database_path=destination,
        export_path=export_path,
        auto_export=False,
    ) as store:
        second_counts = store.table_counts()
    backup_database(pre_migration_backup, restored)
    restored_connection = sqlite3.connect(restored)
    try:
        restored_connection.execute('BEGIN')
        restored_connection.execute('ALTER TABLE events RENAME TO legacy_events')
        restored_integrity = historical_integrity(restored_connection)
        restored_connection.rollback()
    finally:
        restored_connection.close()
    if first.legacy_event_count == ORIGINAL_HISTORICAL_EVENT_COUNT:
        if first.legacy_sequence_sha256 != ORIGINAL_HISTORICAL_SEQUENCE_SHA256:
            raise RuntimeError('42-event rehearsal did not reproduce the checkpoint digest')
    idempotent = (
        not second.applied
        and first_counts == second_counts
        and before_idempotency_hash == second_file_hash
    )
    if not idempotent:
        raise RuntimeError('migration idempotency check failed')
    return {
        'source': {
            'path': str(source),
            'sha256': file_sha256(source),
        },
        'pre_migration_backup': {
            'path': str(pre_migration_backup),
            'sha256': file_sha256(pre_migration_backup),
        },
        'migrated_database': {
            'path': str(destination),
            'sha256_after_first_migration': first_file_hash,
            'sha256_before_idempotency_check': before_idempotency_hash,
            'sha256_after_idempotency_check': second_file_hash,
            'table_counts': first_counts,
        },
        'public_export': {
            'path': str(export_path),
            'sha256': file_sha256(export_path),
        },
        'first_migration': asdict(first),
        'second_migration': asdict(second),
        'idempotent': idempotent,
        'restoration': {
            'path': str(restored),
            'sha256': file_sha256(restored),
            'legacy_event_count': restored_integrity['count'],
            'legacy_sequence_sha256': restored_integrity['sequence_sha256'],
            'valid': restored_integrity['valid'],
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ACTIVE_DATABASE)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--export', type=Path, required=True)
    parser.add_argument('--report', type=Path)
    arguments = parser.parse_args(argv)
    result = rehearsal(arguments.source, arguments.destination, arguments.export)
    rendered = json.dumps(result, indent=2, sort_keys=True) + '\n'
    if arguments.report:
        arguments.report.parent.mkdir(parents=True, exist_ok=True)
        arguments.report.write_text(rendered, encoding='utf-8')
    print(rendered, end='')


if __name__ == '__main__':
    main()
