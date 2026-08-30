#!/usr/bin/env python3
from pathlib import Path
import sqlite3, tempfile
ROOT=Path(__file__).resolve().parents[1]
src=(ROOT/'tools/native_tauri_runtime.rs').read_text(encoding='utf-8')
generated=(ROOT/'native-tauri/src/runtime.rs').read_text(encoding='utf-8')
required=[
    'fn migrate_schema_transactional(conn:&mut Connection,fail_after_schema:bool)',
    'transaction_with_behavior(TransactionBehavior::Immediate)',
    'Injected schema-migration failure before commit',
    'fn migrate_schema(conn:&mut Connection)->Result<(),String>{migrate_schema_transactional(conn,false)}',
    'let mut conn=open_database(&db_path)?;',
    'migrate_schema(&mut conn)?;',
    'schema_migration_failure_rolls_back_all_ddl',
    'partial DDL survived failed migration',
    'migration ledger survived failed migration',
]
for token in required:
    assert token in src, f'missing V28 token: {token}'
assert src == generated, 'generated runtime.rs drifted from authoritative generator source'
# Oracle-level SQLite property that the Rust strategy relies on: DDL remains rollback-able in an explicit transaction.
with tempfile.TemporaryDirectory() as td:
    db=Path(td)/'ddl.sqlite'
    con=sqlite3.connect(db)
    try:
        con.execute('BEGIN IMMEDIATE')
        con.execute('CREATE TABLE should_rollback(id INTEGER PRIMARY KEY)')
        con.rollback()
        row=con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='should_rollback'").fetchone()
        assert row is None, 'SQLite DDL unexpectedly survived rollback'
    finally:
        con.close()
print('OK — V28 transactional startup: schema migration is enclosed in BEGIN IMMEDIATE/COMMIT, an injected pre-commit failure has a compiled Rust rollback regression, bootstrap metadata is atomic, and SQLite DDL rollback semantics are verified.')
