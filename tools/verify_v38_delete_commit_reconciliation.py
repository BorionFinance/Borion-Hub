#!/usr/bin/env python3
from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]
adapter=(ROOT/'frontend/js/desktop/01-desktop-storage-adapter.js').read_text(encoding='utf-8')
for token in ("desktop_list_deleted_profiles',{limit:500,verifyProfileId:id}",'item.backupAvailable===true&&item.backupVerified===true','!stillPresent&&tombstone','reconciled:true'):
    if token not in adapter: raise SystemExit(f'FAIL — V38 delete reconciliation missing: {token}')
subprocess.run(['node','tests/test_desktop_delete_commit_reconciliation.mjs'],cwd=ROOT,check=True)
print('OK — V38 delete reconciliation: ambiguous delete success requires profile absence plus cryptographically verified restorable tombstone evidence.')
