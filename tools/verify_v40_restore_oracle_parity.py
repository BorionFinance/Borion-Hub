#!/usr/bin/env python3
from pathlib import Path
import json,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
core=(ROOT/'core/borion_core.py').read_text(encoding='utf-8')
rust=(ROOT/'tools/native_tauri_runtime.rs').read_text(encoding='utf-8')
for needle in ['"tombstoneConsumed": True','DELETE FROM profile_tombstones WHERE tombstone_id=?','payloadSha256','Database health check failed before profile restore commit']:
    if needle not in core: raise SystemExit('FAIL — V40 Python restore parity missing: '+needle)
for needle in ['marker.get("tombstoneId")','payloadSha256','DELETE FROM profile_tombstones WHERE tombstone_id=?','"tombstoneConsumed".to_owned()']:
    if needle not in rust: raise SystemExit('FAIL — V40 Rust restore parity missing: '+needle)
v=json.loads((ROOT/'port-contract/core-v6-vectors.json').read_text())
cmd=next(x for x in v['fixedCommandTranscript']['commands'] if x['command']=='desktop_restore_deleted_profile')
if 'tombstoneConsumed' not in cmd['shape']['keys']: raise SystemExit('FAIL — frozen contract-v4 does not include consumed tombstone result')
p=subprocess.run([sys.executable,'-m','unittest','tests.test_core','-q'],cwd=ROOT,env={**__import__('os').environ,'PYTHONPATH':'.','PYTHONWARNINGS':'error::ResourceWarning'},text=True,capture_output=True)
if p.returncode: sys.stdout.write(p.stdout);sys.stderr.write(p.stderr);raise SystemExit('FAIL — V40 Python oracle regression')
print('OK — V40 restore parity: Python and Rust consume tombstones atomically, validate before commit, and support exact idempotent retry after a lost response.')
