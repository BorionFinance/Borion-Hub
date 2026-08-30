#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
for rel in ('tools/native_tauri_runtime.rs','tools/native_tauri_backup.rs','native-tauri/src/runtime.rs','native-tauri/src/backup.rs','native-tauri/src/lib.rs','native-tauri/src/main.rs'):
    text=(ROOT/rel).read_text(encoding='utf-8')
    prod=text.split('#[cfg(test)]',1)[0]
    for token in ('.unwrap()', '.expect(', 'panic!('):
        if token in prod:
            raise SystemExit(f'FAIL — production runtime contains {token}: {rel}')
for token in (
  'Reference audit report is not an object',
  'Validated profile id disappeared during save_profiles',
  'Validated config object disappeared before save',
  'Validated entity family disappeared before tombstone write',
):
    if token not in (ROOT/'tools/native_tauri_runtime.rs').read_text(encoding='utf-8'):
        raise SystemExit(f'FAIL — expected fail-closed replacement missing: {token}')
print('OK — V29 production panic audit: Tauri runtime command/startup paths contain no unwrap(), expect() or panic!(); prior validated invariants now fail closed with structured errors.')
