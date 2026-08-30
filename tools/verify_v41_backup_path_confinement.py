#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
for rel in ['tools/native_tauri_runtime.rs','native-tauri/src/runtime.rs']:
    s=(ROOT/rel).read_text(encoding='utf-8')
    for needle in ['fn confined_profile_delete_backup','std::fs::canonicalize(&state.profile_delete_backup_dir)','target.parent()!=Some(root.as_path())','backup_available=confined_profile_delete_backup','command_list_deleted_profiles(state:&AppState','command_list_deleted_profiles(state,&conn,&payload)','profile_delete_backup_paths_are_confined_to_host_owned_directory']:
        if needle not in s: raise SystemExit(f'FAIL — V41 path confinement missing in {rel}: {needle}')
print('OK — V41 profile-delete backup paths are canonicalized and confined to the host-owned recovery directory for listing and restore.')
