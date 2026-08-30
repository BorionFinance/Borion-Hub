from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parents[1]
core=(root/'core/borion_core.py').read_text(); rust=(root/'native-tauri/src/runtime.rs').read_text(); tmpl=(root/'tools/native_tauri_runtime.rs').read_text()
for text,label in [(core,'python'),(rust,'rust'),(tmpl,'rust-template')]:
    for needle in ['profileRestoreReceipt:','lastProfileRestore']:
        if needle not in text: raise SystemExit(f'FAIL — V46 {label} missing {needle}')
if 'restore_receipt_key' not in rust or 'restore_receipt_key' not in tmpl: raise SystemExit('FAIL — V46 Rust receipt key helper missing')
cmd=[sys.executable,'-m','unittest','tests.test_core.CoreTests.test_restore_receipt_is_tombstone_specific_across_multiple_restores']
r=subprocess.run(cmd,cwd=root,text=True,capture_output=True)
if r.returncode: print(r.stdout);print(r.stderr,file=sys.stderr);raise SystemExit(r.returncode)
print('OK — V46 tombstone-specific restore receipts survive later restores and preserve lost-response idempotency.')
