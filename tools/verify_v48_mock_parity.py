from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parents[1]; runtime=(root/'frontend/js/desktop/00-desktop-runtime.js').read_text()
for needle in ['preservedDatabaseProfiles','__desktopRestoreReceipts','tombstoneConsumed:true','s.__desktopDeletedProfiles=deleted.filter']:
    if needle not in runtime: raise SystemExit('FAIL — V48 mock/native parity missing '+needle)
r=subprocess.run(['node',str(root/'tests/test_desktop_mock_parity.mjs')],cwd=root,text=True,capture_output=True)
if r.returncode: print(r.stdout);print(r.stderr,file=sys.stderr);raise SystemExit(r.returncode)
print(r.stdout.strip());print('OK — V48 mock runtime lifecycle parity verified.')
