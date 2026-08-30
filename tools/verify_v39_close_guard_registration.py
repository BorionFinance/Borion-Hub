#!/usr/bin/env python3
from pathlib import Path
import subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
src=(ROOT/'frontend/js/desktop/01-desktop-storage-adapter.js').read_text(encoding='utf-8')
for needle in ['closeGuardPromise:null','ensureCloseGuard(attempts=20,delayMs=25)','DESKTOP_CLOSE_GUARD_UNAVAILABLE','await this.ensureCloseGuard()','store.ensureCloseGuard(4,25)']:
    if needle not in src: raise SystemExit('FAIL — V39 close-guard hardening missing: '+needle)
p=subprocess.run(['node',str(ROOT/'tests/test_desktop_close_guard_registration.mjs')],cwd=ROOT,text=True,capture_output=True)
if p.returncode: sys.stdout.write(p.stdout);sys.stderr.write(p.stderr);raise SystemExit('FAIL — V39 runtime test failed')
if 'V39 close-guard registration' not in p.stdout: raise SystemExit('FAIL — V39 success marker missing')
print(p.stdout.strip())
