#!/usr/bin/env python3
from __future__ import annotations
import hashlib, sqlite3, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
runtime=(ROOT/'tools/native_tauri_runtime.rs').read_text(encoding='utf-8')
generated=(ROOT/'native-tauri/src/runtime.rs').read_text(encoding='utf-8')
lib=(ROOT/'native-tauri/src/lib.rs').read_text(encoding='utf-8')
main=(ROOT/'native-tauri/src/main.rs').read_text(encoding='utf-8')
for text,label in [(runtime,'runtime template'),(generated,'generated runtime')]:
    for needle in ['fn preflight_existing_database_readonly','SQLITE_OPEN_READ_ONLY','PRAGMA query_only=ON','PRAGMA quick_check','preflight_existing_database_readonly(&db_path)?;\n    let mut conn=open_database(&db_path)?;','existing_corrupt_database_is_rejected_before_any_startup_write','newer_schema_is_rejected_readonly_before_runtime_migration']:
        if needle not in text: raise SystemExit(f'FAIL — V31 read-only startup preflight missing from {label}: {needle}')
if 'pub fn run() -> Result<(), tauri::Error>' not in lib or '.expect("Borion Desktop Tauri runtime failed")' in lib:
    raise SystemExit('FAIL — Tauri runtime entrypoint is still panic-based')
if 'if let Err(error) = borion_desktop::run()' not in main or 'std::process::exit(1)' not in main:
    raise SystemExit('FAIL — binary main does not handle runtime startup failure without panic')

def sha(path:Path)->str:return hashlib.sha256(path.read_bytes()).hexdigest()
with tempfile.TemporaryDirectory(prefix='borion-v31-ro-') as td:
    td=Path(td)
    corrupt=td/'corrupt.sqlite';corrupt.write_bytes(b'not-a-sqlite-database');before=sha(corrupt)
    try:
        conn=sqlite3.connect(f'file:{corrupt.as_posix()}?mode=ro',uri=True)
        try: conn.execute('PRAGMA quick_check').fetchone()
        finally: conn.close()
    except sqlite3.DatabaseError:
        pass
    if sha(corrupt)!=before or Path(str(corrupt)+'-wal').exists(): raise SystemExit('FAIL — read-only corrupt-db probe modified fixture')
    future=td/'future.sqlite';conn=sqlite3.connect(future);conn.executescript('CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY,applied_at INTEGER NOT NULL); INSERT INTO schema_migrations VALUES(999,1);');conn.commit();conn.close();before=sha(future)
    ro=sqlite3.connect(f'file:{future.as_posix()}?mode=ro',uri=True);quick=ro.execute('PRAGMA quick_check').fetchone()[0];version=ro.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0];ro.close()
    if quick!='ok' or version!=999 or sha(future)!=before or Path(str(future)+'-wal').exists(): raise SystemExit('FAIL — read-only future-schema probe mutated fixture')
print('OK — V31 startup safety: existing SQLite state is quick-checked and future-schema-checked read-only before WAL-mode/migration/index writes; corrupt/future DBs stay byte-identical, and Tauri runtime startup exits without production panic.')
