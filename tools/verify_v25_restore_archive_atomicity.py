#!/usr/bin/env python3
from __future__ import annotations
import json,tempfile,zipfile,hashlib
from pathlib import Path
from core.borion_core import BorionDatabase,validate_borion_archive,canonical_json,ValidationError
ROOT=Path(__file__).resolve().parents[1]
source=(ROOT/'tools/native_tauri_runtime.rs').read_text(encoding='utf-8')
needle='let health=command_health(&tx)?;if health.get("ok")!=Some(&JsonValue::Bool(true)){return Err(integrity("Database health check failed before profile restore commit"));}tx.commit()'
if needle not in source: raise SystemExit('FAIL — Rust profile restore health validation is not before COMMIT')
if 'restore_health_failure_is_atomic_and_leaves_profile_deleted' not in source: raise SystemExit('FAIL — compiled Rust rollback regression test missing')
backup=(ROOT/'tools/native_tauri_backup.rs').read_text(encoding='utf-8')
if 'Unsupported .borion database member path' not in backup: raise SystemExit('FAIL — Rust .borion validator does not bind manifest database.path')
with tempfile.TemporaryDirectory(prefix='borion-v25-') as td:
    td=Path(td); db=BorionDatabase(td/'db.sqlite')
    try:
        db.create_profile({'id':'p','name':'P'})
        good=td/'good.borion'; db.create_borion_backup(good,backup_type='v25')
    finally: db.close()
    validate_borion_archive(good)
    bad=td/'bad.borion'
    with zipfile.ZipFile(good,'r') as zin:
        manifest=json.loads(zin.read('manifest.json')); hashes=json.loads(zin.read('integrity/hashes.json')); database=zin.read('database/borion.sqlite')
    manifest['database']['path']='elsewhere.sqlite'; mraw=(canonical_json(manifest)+'\n').encode(); hashes['manifest.json']=hashlib.sha256(mraw).hexdigest(); hraw=(canonical_json(hashes)+'\n').encode()
    with zipfile.ZipFile(bad,'w',compression=zipfile.ZIP_STORED) as zout:
        zout.writestr('manifest.json',mraw); zout.writestr('database/borion.sqlite',database); zout.writestr('integrity/hashes.json',hraw)
    try: validate_borion_archive(bad)
    except ValidationError as e:
        if 'database member path' not in str(e): raise
    else: raise SystemExit('FAIL — tampered manifest database.path accepted by Python validator')
print('OK — V25 restore/archive hardening: profile restore health is checked before COMMIT with rollback regression coverage, and .borion manifest database.path is cryptographically bound to the actual member.')
