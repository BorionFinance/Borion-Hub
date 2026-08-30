#!/usr/bin/env python3
from __future__ import annotations
import json,re,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def fail(msg): raise SystemExit('FAIL — '+msg)

def main():
    matrix=json.loads((ROOT/'release/NATIVE_PORT_MATRIX.json').read_text(encoding='utf-8'))
    commands=[x['command'] for x in matrix.get('commands',[])]
    if len(commands)!=46 or len(set(commands))!=46: fail('native matrix must contain 46 unique commands')
    if any(x.get('rustNativeStatus')!='source-prepared-uncompiled' for x in matrix['commands']): fail('all commands must be source-prepared-uncompiled')
    if (matrix.get('sourcePreparedCommandCount'),matrix.get('nativePortPendingCommandCount'),matrix.get('compiledParityPassedCommandCount'),matrix.get('webviewGrantedCommandCount'))!=(46,0,0,0): fail('native source/parity/ACL counters are inconsistent')

    rust=(ROOT/'native-rust/src/lib.rs').read_text(encoding='utf-8')
    json_rs=(ROOT/'native-rust/src/json.rs').read_text(encoding='utf-8')
    sha=(ROOT/'native-rust/src/sha256.rs').read_text(encoding='utf-8')
    domain=(ROOT/'native-rust/src/domain.rs').read_text(encoding='utf-8')
    archive=(ROOT/'native-rust/src/archive.rs').read_text(encoding='utf-8')
    for module in ('pub mod json;','pub mod sha256;','pub mod domain;','pub mod archive;'):
        if module not in rust: fail(f'missing native core module: {module}')
    for token in ('DuplicateKey','MaximumDepthExceeded','InvalidUnicode','NonFiniteNumber','MAX_JSON_DEPTH'):
        if token not in json_rs: fail(f'strict JSON guard missing: {token}')
    for token in ('Sha256State','finalize_hex','sha256_hex'):
        if token not in sha: fail(f'SHA-256 primitive missing: {token}')
    critical=re.search(r'pub const CRITICAL_DATA_GUARD_PATHS:.*?= &\[(.*?)\];',domain,re.S)
    if not critical or len(re.findall(r'&\[',critical.group(1)))!=15: fail('Data Guard must freeze exactly 15 critical collection paths')
    for token in ('build_reference_issues','validate_profile_transition','detect_suspicious_profile_drop','newly_introduced_reference_issues','apply_entity_mutation'):
        if token not in domain: fail(f'domain guard missing: {token}')
    if len(re.findall(r'\("[a-z_]+",\s*"[^"]+"\)',rust))<11: fail('entity family/path surface appears incomplete')
    for token in ('write_store_zip','inspect_store_zip','MAX_BORION_UNCOMPRESSED','CRC32 mismatch','unsafe ZIP member name','Sha256State'):
        if token not in archive: fail(f'.borion Store archive primitive missing: {token}')

    runtime=(ROOT/'native-tauri/src/runtime.rs').read_text(encoding='utf-8')
    backup=(ROOT/'native-tauri/src/backup.rs').read_text(encoding='utf-8')
    lib=(ROOT/'native-tauri/src/lib.rs').read_text(encoding='utf-8')
    if 'NativePortPending' in runtime or 'NativePortPending' in backup: fail('source-prepared runtime still contains NativePortPending')
    wrappers=re.findall(r'^fn (desktop_[a-z0-9_]+)\(state: tauri::State<runtime::AppState>',lib,re.M)
    if wrappers!=commands: fail('Tauri wrappers do not match matrix order exactly')
    for token in ('command_create_backup','command_delete_profile','command_restore_deleted_profile','command_compound','command_crud','TransactionBehavior::Immediate','InvokeBody::Raw'):
        if token not in runtime: fail(f'Tauri runtime source path missing: {token}')
    for token in ('VACUUM INTO ?1','write_store_zip','validate_backup','extract_verified_database','rotate_managed_backups','integrity_check','foreign_key_check'):
        if token not in backup: fail(f'native backup source path missing: {token}')
    for forbidden in ('std::process::Command','Command::new(','shell::'):
        if forbidden in runtime or forbidden in backup: fail(f'generic process/shell authority introduced: {forbidden}')
    # Filesystem destinations are host-owned AppState paths; IPC payload must never expose a path argument.
    if re.search(r'payload\.get\("(?:path|destination|directory|backupDir)"\)',runtime): fail('WebView payload can influence a native filesystem destination')

    frontend=(ROOT/'frontend/js/desktop/00-desktop-runtime.js').read_text(encoding='utf-8')
    for token in ('TextEncoder','TextDecoder','fatal:true','rawPayload','decodeNativeResponse'):
        if token not in frontend: fail(f'raw strict Tauri transport missing: {token}')

    print('OK — native source preparation: 46/46 command source paths, 0 parity-passed, 0 WebView-granted; strict JSON/SHA-256/Data Guard/reference audit/CRUD/compound/.borion backup paths present and generic process/shell authority absent.')
    return 0
if __name__=='__main__': raise SystemExit(main())
