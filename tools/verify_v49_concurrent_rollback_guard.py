from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parents[1]
core=(root/'core/borion_core.py').read_text();rust=(root/'native-tauri/src/runtime.rs').read_text();tmpl=(root/'tools/native_tauri_runtime.rs').read_text()
expected = {
    'python': 'rollback was refused because the profile changed concurrently',
    'rust': 'Rollback refused because the profile changed concurrently before the atomic recovery transaction',
    'template': 'Rollback refused because the profile changed concurrently before the atomic recovery transaction',
}
for text,label in [(core,'python'),(rust,'rust'),(tmpl,'template')]:
    for needle in [expected[label], 'candidate_sha']:
        if needle not in text:
            raise SystemExit(f'FAIL — V49 {label} rollback CAS guard missing {needle}')
r=subprocess.run([sys.executable,'-m','unittest','tests.test_core.CoreTests.test_post_commit_rollback_refuses_to_clobber_concurrent_newer_revision'],cwd=root,text=True,capture_output=True)
if r.returncode: print(r.stdout);print(r.stderr,file=sys.stderr);raise SystemExit(r.returncode)
print('OK — V49 post-commit rollback refuses to overwrite a newer concurrent profile revision.')
