from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parents[1]
s=(root/'frontend/js/desktop/01-desktop-storage-adapter.js').read_text()
for needle in ['async drainForProfileDelete(profileId)','await this.flushProfiles();','await this.flushConfig();','await this.drainForProfileDelete(id);','DESKTOP_PROFILE_DELETE_DRAIN_INCOMPLETE']:
    if needle not in s: raise SystemExit('FAIL — V45 profile-delete lifecycle barrier missing: '+needle)
r=subprocess.run(['node',str(root/'tests/test_desktop_delete_metadata_barrier.mjs')],text=True,capture_output=True)
if r.returncode: print(r.stdout);print(r.stderr,file=sys.stderr);raise SystemExit(r.returncode)
print(r.stdout.strip())
print('OK — V45 delete metadata barrier is present and behaviorally verified.')
