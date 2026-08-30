#!/usr/bin/env python3
from pathlib import Path
import os,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
core=(ROOT/'core/borion_core.py').read_text(encoding='utf-8')
for needle in ['profile_raw_json FROM profile_tombstones','profile_raw != tombstone_profile_raw','Deleted profile metadata does not match tombstone/backup integrity metadata']:
 if needle not in core: raise SystemExit('FAIL — V43 Python metadata binding missing: '+needle)
for rel in ['tools/native_tauri_runtime.rs','native-tauri/src/runtime.rs']:
 s=(ROOT/rel).read_text(encoding='utf-8')
 for needle in ['backup_path,profile_raw_json FROM profile_tombstones','profile_raw!=tomb_profile_raw','Deleted profile metadata does not match tombstone/backup integrity metadata']:
  if needle not in s: raise SystemExit(f'FAIL — V43 Rust metadata binding missing in {rel}: {needle}')
p=subprocess.run([sys.executable,'-m','unittest','tests.test_core','-q'],cwd=ROOT,env={**os.environ,'PYTHONPATH':'.','PYTHONWARNINGS':'error::ResourceWarning'},text=True,capture_output=True)
if p.returncode: sys.stdout.write(p.stdout);sys.stderr.write(p.stderr);raise SystemExit('FAIL — V43 tampered-metadata regression')
print('OK — V43 restore binds the verified backup to the exact tombstone profile metadata as well as the finance payload hash.')
