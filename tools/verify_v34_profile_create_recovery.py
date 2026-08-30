#!/usr/bin/env python3
from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]
adapter=(ROOT/'frontend/js/desktop/01-desktop-storage-adapter.js').read_text(encoding='utf-8')
for token in ('async _ensureProfileCreated(profile)','if(this.revisions.has(id))','desktop_load_account','same(existing,profile)','reconciled:true'):
    if token not in adapter: raise SystemExit(f'FAIL — V34 profile-create recovery missing: {token}')
subprocess.run(['node','tests/test_desktop_profile_create_recovery.mjs'],cwd=ROOT,check=True)
print('OK — V34 profile-create recovery: partial create success and lost IPC responses reconcile without duplicate native profile creation.')
