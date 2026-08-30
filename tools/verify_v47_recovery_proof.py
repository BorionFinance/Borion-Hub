from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parents[1]
core=(root/'core/borion_core.py').read_text(); rust=(root/'native-tauri/src/runtime.rs').read_text(); js=(root/'frontend/js/desktop/01-desktop-storage-adapter.js').read_text()
for needle in ['verifyProfileId','backupVerified','_deleted_profile_backup_binding_ok']:
    if needle not in core: raise SystemExit('FAIL — V47 Python recovery proof missing '+needle)
for needle in ['verifyProfileId','backupVerified','deleted_profile_backup_binding_ok']:
    if needle not in rust: raise SystemExit('FAIL — V47 Rust recovery proof missing '+needle)
for needle in ['verifyProfileId:id','backupVerified===true']:
    if needle not in js: raise SystemExit('FAIL — V47 frontend delete reconciliation does not demand deep recovery proof')
for test in ['tests.test_core.CoreTests.test_deleted_profile_listing_can_deep_verify_recovery_binding']:
    r=subprocess.run([sys.executable,'-m','unittest',test],cwd=root,text=True,capture_output=True)
    if r.returncode: print(r.stdout);print(r.stderr,file=sys.stderr);raise SystemExit(r.returncode)
r=subprocess.run(['node',str(root/'tests/test_desktop_delete_commit_reconciliation.mjs')],cwd=root,text=True,capture_output=True)
if r.returncode: print(r.stdout);print(r.stderr,file=sys.stderr);raise SystemExit(r.returncode)
print('OK — V47 ambiguous delete reconciliation requires a cryptographically verified tombstone backup binding, not file existence alone.')
