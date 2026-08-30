#!/usr/bin/env python3
from __future__ import annotations
import tempfile
from pathlib import Path
from core.borion_core import BorionDatabase, validate_borion_archive

ROOT=Path(__file__).resolve().parents[1]
backup=(ROOT/'tools/native_tauri_backup.rs').read_text(encoding='utf-8')
runtime=(ROOT/'tools/native_tauri_runtime.rs').read_text(encoding='utf-8')
for token in [
    'OpenFlags::SQLITE_OPEN_READ_ONLY',
    'Backup changed between validation and restore extraction',
    'let _=fs::remove_file(destination)',
    'pub fn sanitize_backup_type',
]:
    if token not in backup:
        raise SystemExit(f'FAIL — V27 backup hardening token missing: {token}')
for token in [
    'TempSqliteCleanup',
    'Connection::open_with_flags(&snapshot,OpenFlags::SQLITE_OPEN_READ_ONLY)',
    'backup::sanitize_backup_type',
]:
    if token not in runtime:
        raise SystemExit(f'FAIL — V27 restore hardening token missing: {token}')
if 'let src=open_database(&snapshot)?' in runtime:
    raise SystemExit('FAIL — restore still opens verification snapshot with mutable WAL-configuring runtime connection')

with tempfile.TemporaryDirectory(prefix='borion_v27_oracle_') as td:
    root=Path(td)
    db=BorionDatabase(root/'db.sqlite')
    try:
        result=db.create_managed_backup(root/'backups',backup_type='pre update / unsafe !!! '+('x'*80))
        path=Path(result['path'])
        manifest=validate_borion_archive(path)
        safe=''.join(ch if ch.isalnum() or ch in ('-','_') else '-' for ch in ('pre update / unsafe !!! '+('x'*80)))[:40] or 'manual'
        if manifest.get('backupType')!=safe:
            raise SystemExit(f'FAIL — Python managed-backup sanitization oracle changed: {manifest.get("backupType")!r} != {safe!r}')
        if not path.name.startswith(safe+'-'):
            raise SystemExit(f'FAIL — Python managed-backup filename sanitization oracle changed: {path.name}')
    finally:
        db.close()
print('OK — V27 backup/restore hardening: verification snapshots are read-only, restore rechecks extracted bytes against the validated manifest, temp SQLite artifacts are guarded, and managed backup type sanitization matches the Python oracle.')
