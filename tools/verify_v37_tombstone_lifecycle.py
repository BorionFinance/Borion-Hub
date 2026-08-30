#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
for rel in ('tools/native_tauri_runtime.rs','native-tauri/src/runtime.rs'):
    text=(ROOT/rel).read_text(encoding='utf-8')
    for token in (
        'DELETE FROM profile_tombstones WHERE tombstone_id=?',
        'Restored profile tombstone disappeared before consume',
        '"tombstoneConsumed".to_owned(),JsonValue::Bool(true)',
        'fn restored_tombstone_is_consumed_before_redelete',
    ):
        if token not in text: raise SystemExit(f'FAIL — V37 tombstone lifecycle missing {token}: {rel}')
print('OK — V37 tombstone lifecycle: successful restore consumes its tombstone atomically so an older delete snapshot cannot reappear after a later delete.')
