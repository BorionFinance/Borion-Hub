#!/usr/bin/env python3
from __future__ import annotations
import importlib.util, json, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
PREFLIGHT=ROOT/'tools/native_build_preflight.py'
spec=importlib.util.spec_from_file_location('pre',PREFLIGHT); pre=importlib.util.module_from_spec(spec); spec.loader.exec_module(pre)
cur=pre.build_report(ROOT)
if cur.get('reportVersion')!=4: raise SystemExit('FAIL — V81 preflight schema is not v4')
locks=cur.get('cargoLocks') or {}
if set(locks)!={'nativeTauri','nativeRust'}: raise SystemExit('FAIL — V81 preflight does not expose both lockfiles')
if locks['nativeTauri'].get('present') or locks['nativeRust'].get('present'): raise SystemExit('FAIL — sealed checkpoint unexpectedly contains generated Cargo.lock')
for blocker in ('CARGO_LOCK_MISSING','TAURI_CARGO_LOCK_MISSING','NATIVE_RUST_CARGO_LOCK_MISSING'):
    if blocker not in cur.get('blockers',[]): raise SystemExit('FAIL — V81 missing blocker: '+blocker)
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
smoke=(ROOT/'release/windows/run_compiled_command_smoke.ps1').read_text(encoding='utf-8')
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ["$coreLock = Join-Path $RustCore 'Cargo.lock'",'Run PREPARAR_LOCKS_WINDOWS.cmd, review both printed hashes',"nativeRustCargoLockSha256=$coreLockAfter"]:
    if token not in build: raise SystemExit('FAIL — V81 build dual-lock token missing: '+token)
for token in ["$coreLock = Join-Path $Root 'native-rust\\Cargo.lock'",'$coreBefore','$coreAfter','--native-rust-cargo-lock-sha256 $coreAfter']:
    if token not in smoke: raise SystemExit('FAIL — V81 smoke dual-lock token missing: '+token)
for token in ['native-rust/Cargo.lock provenance differs from candidate build','source provenance native-rust/Cargo.lock differs from candidate build']:
    if token not in final: raise SystemExit('FAIL — V81 final dual-lock token missing: '+token)
# Durable compiled evidence must carry both hashes.
mat=json.loads((ROOT/'release/NATIVE_PORT_MATRIX.json').read_text()); vec=json.loads((ROOT/'port-contract/core-v6-vectors.json').read_text())
cmds=[x['command'] for x in mat['commands']]; neg=[x['name'] for x in vec['commandNegativeTranscript']['cases']]
lines=[*(f'BORION_COMPILED_SMOKE_PASS:{x}' for x in cmds),*(f'BORION_CONTRACT_V4_PASS:{x}' for x in cmds),*(f'BORION_NEGATIVE_CONTRACT_V4_PASS:{x}' for x in neg)]
with tempfile.TemporaryDirectory(prefix='borion-v81-') as td:
    t=Path(td); transcript=t/'t.txt'; out=t/'o.json'; transcript.write_text('\n'.join(lines)+'\n')
    q=subprocess.run([sys.executable,str(ROOT/'tools/verify_compiled_smoke_evidence.py'),'--transcript',str(transcript),'--out',str(out),'--oracle-contract-verified','--candidate-run-id','11111111-1111-4111-8111-111111111111','--cargo-lock-sha256','a'*64,'--native-rust-cargo-lock-sha256','b'*64,'--contract-vector-sha256','c'*64,'--native-matrix-sha256','d'*64],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if q.returncode: raise SystemExit('FAIL — V81 durable dual-lock evidence rejected: '+q.stdout)
    prov=json.loads(out.read_text())['provenance']
    if prov.get('cargoLockSha256')!='a'*64 or prov.get('nativeRustCargoLockSha256')!='b'*64: raise SystemExit('FAIL — V81 durable evidence lost one Cargo.lock hash')
print('OK — V81 dual Cargo.lock: bootstrap/readiness/smoke/provenance/final gate cover native-tauri and native-rust independently.')
