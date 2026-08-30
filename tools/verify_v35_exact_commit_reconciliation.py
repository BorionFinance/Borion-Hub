#!/usr/bin/env python3
from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]
adapter=(ROOT/'frontend/js/desktop/01-desktop-storage-adapter.js').read_text(encoding='utf-8')
for token in ('async _reconcileExactProfile(profileId,desiredData,originalError)','same(nativeData,desiredData)','queueEntityMutation(profileId,mutation,desiredData)','queueCompoundMutation(profileId,operations,desiredData)'):
    if token not in adapter: raise SystemExit(f'FAIL — V35 exact-commit reconciliation missing: {token}')
subprocess.run(['node','tests/test_desktop_exact_commit_reconciliation.mjs'],cwd=ROOT,check=True)
print('OK — V35 exact-commit reconciliation: ambiguous committed saves recover only on exact native snapshot equality; real conflicts remain fail-closed.')
