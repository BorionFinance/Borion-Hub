#!/usr/bin/env python3
from __future__ import annotations
import json, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
node_test=ROOT/'tests/test_desktop_close_durability.mjs'
adapter=(ROOT/'frontend/js/desktop/01-desktop-storage-adapter.js').read_text(encoding='utf-8')
cap=json.loads((ROOT/'native-tauri/capabilities/main.json').read_text(encoding='utf-8'))
promote=(ROOT/'tools/promote_acl_from_evidence.py').read_text(encoding='utf-8')
generator=(ROOT/'tools/generate_tauri_scaffold.py').read_text(encoding='utf-8')
required=[
    'drainForClose()', 'installCloseGuard()', 'onCloseRequested', 'event.preventDefault()',
    'await this.flushProfiles()', 'await this.flushConfig()', 'await appWindow.close()',
    '_scheduleFullProfileFallback', 'configPersistedGeneration', 'profilesPersistedGeneration'
]
for needle in required:
    if needle not in adapter: raise SystemExit('FAIL — V30 close durability source missing: '+needle)
expected=['core:default','core:window:allow-close']
if cap.get('permissions')!=expected: raise SystemExit('FAIL — sealed capability must grant only core default + close-after-drain authority')
if '"core:window:allow-close"' not in generator: raise SystemExit('FAIL — deterministic scaffold generator does not preserve close authority')
if "'core:window:allow-close'" not in promote: raise SystemExit('FAIL — evidence ACL promotion does not preserve close-after-drain authority')
proc=subprocess.run(['node',str(node_test)],cwd=ROOT,text=True,capture_output=True)
if proc.returncode:
    sys.stdout.write(proc.stdout);sys.stderr.write(proc.stderr);raise SystemExit('FAIL — V30 close durability runtime regression failed')
if 'Desktop close durability:' not in proc.stdout: raise SystemExit('FAIL — close durability test did not report expected success marker')
print('OK — V30 close durability: pending profile/config/profile-list writes drain before Tauri close, transient narrow writes fall back safely, persistent failure keeps the window open, and only close-after-drain window authority is granted.')
