#!/usr/bin/env python3
from pathlib import Path
import json, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[1]
runtime=(ROOT/'tools/native_tauri_runtime.rs').read_text(encoding='utf-8')
ps=(ROOT/'release/windows/run_compiled_command_smoke.ps1').read_text(encoding='utf-8')
candidate=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
matrix=json.loads((ROOT/'release/NATIVE_PORT_MATRIX.json').read_text(encoding='utf-8'))
commands=[x['command'] for x in matrix['commands']]
vectors=json.loads((ROOT/'port-contract/core-v6-vectors.json').read_text(encoding='utf-8'))
negative_cases=[x['name'] for x in (vectors.get('commandNegativeTranscript') or {}).get('cases',[])]
errors=[]
def need(text,needle,label):
    if needle not in text: errors.append(f'missing {label}: {needle}')
def forbid(text,needle,label):
    if needle in text: errors.append(f'forbidden {label}: {needle}')
need(runtime,'BORION_COMPILED_SMOKE_PASS:{command}','compiled marker helper')
for command in [x['command'] for x in matrix['commands'] if x['kind']=='fixed']:
    need(runtime,f'compiled_smoke_pass("{command}")',f'fixed compiled marker {command}')
for needle,label in [
 ('compiled_smoke_pass(&create_command)','CRUD create markers'),
 ('compiled_smoke_pass(&update_command)','CRUD update markers'),
 ('compiled_smoke_pass(&delete_command)','CRUD delete markers')]: need(runtime,needle,label)
need(ps,"$IsWindowsHost = ($env:OS -eq 'Windows_NT')",'PowerShell 5.1-compatible Windows detection')
need(ps,"if (-not $IsWindowsHost) { throw 'Compiled command smoke is Windows-only.' }",'Windows-only guard')
forbid(ps,'$IsWindows)','PowerShell-Core-only Windows variable')
need(ps,"@('test','--release','--locked','--target','x86_64-pc-windows-msvc','--','--nocapture')",'locked Windows cargo test with nocapture')
need(ps,'verify_compiled_smoke_evidence.py','evidence parser invocation')
need(ps,"if ($before -ne $after) { throw 'native-tauri/Cargo.lock changed during compiled command smoke.' }",'Tauri lock immutability')
need(ps,"if ($coreBefore -ne $coreAfter) { throw 'native-rust/Cargo.lock changed during compiled command smoke.' }",'native-rust lock immutability')
need(ps,'--native-rust-cargo-lock-sha256 $coreAfter','dual-lock compiled evidence provenance')
need(candidate,'run_compiled_command_smoke.ps1','candidate build compiled-smoke integration')
need(candidate,'compiledCommandSmokeEvidence=$compiledSmokeEvidence','candidate report links evidence')
forbid(candidate,"cargo test --manifest-path (Join-Path $Tauri 'Cargo.toml') --locked --target x86_64-pc-windows-msvc",'duplicate un-audited Tauri test path')

# Prove evidence parser fails closed for missing/duplicate/extra markers and accepts exact 46.
if not errors:
    verifier=ROOT/'tools/verify_compiled_smoke_evidence.py'
    with tempfile.TemporaryDirectory() as td:
        td=Path(td)
        def run(lines):
            f=td/'t.txt'; f.write_text('\n'.join(lines)+'\n')
            return subprocess.run([sys.executable,str(verifier),'--transcript',str(f)],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True).returncode
        exact=[f'BORION_COMPILED_SMOKE_PASS:{c}' for c in commands]+[f'BORION_CONTRACT_V4_PASS:{c}' for c in commands]+[f'BORION_NEGATIVE_CONTRACT_V4_PASS:{c}' for c in negative_cases]
        if run(exact)!=0: errors.append('evidence parser rejected exact 46-command + 20-negative transcript')
        if run(exact[:-1])==0: errors.append('evidence parser accepted missing command')
        if run(exact+[exact[0]])==0: errors.append('evidence parser accepted duplicate command')
        if run(exact+['BORION_COMPILED_SMOKE_PASS:desktop_fake'])==0: errors.append('evidence parser accepted unexpected command')
if errors:
    print('FAIL — compiled command smoke pipeline gate')
    for e in errors: print(' -',e)
    raise SystemExit(1)
print('OK — compiled command smoke pipeline: 46 command markers are source-covered; Windows locked test captures transcript; parser accepts exact matrix only and rejects missing/duplicate/extra markers; candidate build records evidence without promoting oracle parity.')
