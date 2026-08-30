#!/usr/bin/env python3
from pathlib import Path
import os,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
core=(ROOT/'core/borion_core.py').read_text(encoding='utf-8')
if 'backup_path.unlink(missing_ok=True)' not in core: raise SystemExit('FAIL — Python failed-delete backup cleanup missing')
for rel in ['tools/native_tauri_runtime.rs','native-tauri/src/runtime.rs']:
 s=(ROOT/rel).read_text(encoding='utf-8')
 for needle in ['struct DeleteBackupCleanup','armed:bool','backup_cleanup=DeleteBackupCleanup::new','backup_cleanup.disarm()']:
  if needle not in s: raise SystemExit(f'FAIL — V42 Rust orphan cleanup missing in {rel}: {needle}')
p=subprocess.run([sys.executable,'-m','unittest','tests.test_core','-q'],cwd=ROOT,env={**os.environ,'PYTHONPATH':'.','PYTHONWARNINGS':'error::ResourceWarning'},text=True,capture_output=True)
if p.returncode: sys.stdout.write(p.stdout);sys.stderr.write(p.stderr);raise SystemExit('FAIL — V42 oracle regression')
print('OK — V42 failed profile-delete transactions remove their just-created orphan backup while successful deletes retain the tombstone-backed backup.')
