from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parents[1]
core=(root/'core/borion_core.py').read_text();rust=(root/'native-tauri/src/runtime.rs').read_text();tmpl=(root/'tools/native_tauri_runtime.rs').read_text()
py_begin=core.find('self.conn.execute("BEGIN IMMEDIATE")',core.find('candidate_sha = sha256_bytes'))
py_select=core.find('SELECT revision,sha256,raw_json FROM profile_payloads',py_begin)
if py_begin<0 or py_select<0 or py_begin>py_select: raise SystemExit('FAIL — V50 Python rollback CAS check is not under BEGIN IMMEDIATE')
for text,label in [(rust,'rust'),(tmpl,'template')]:
    begin=text.find('transaction_with_behavior(TransactionBehavior::Immediate)',text.find('candidate_sha=sha256_hex'))
    select=text.find('SELECT revision,sha256,raw_json FROM profile_payloads',begin)
    if begin<0 or select<0 or begin>select: raise SystemExit(f'FAIL — V50 {label} rollback CAS check is not inside Immediate transaction')
r=subprocess.run([sys.executable,'-m','unittest','tests.test_core.CoreTests.test_post_commit_rollback_refuses_to_clobber_concurrent_newer_revision'],cwd=root,text=True,capture_output=True)
if r.returncode: print(r.stdout);print(r.stderr,file=sys.stderr);raise SystemExit(r.returncode)
print('OK — V50 rollback safety check and recovery are serialized under the same immediate writer transaction.')
