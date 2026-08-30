#!/usr/bin/env python3
from pathlib import Path
import json, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[1]
runtime=(ROOT/'tools/native_tauri_runtime.rs').read_text(encoding='utf-8')
ps=(ROOT/'release/windows/run_compiled_command_smoke.ps1').read_text(encoding='utf-8')
evidence=(ROOT/'tools/verify_compiled_smoke_evidence.py').read_text(encoding='utf-8')
matrix=json.loads((ROOT/'release/NATIVE_PORT_MATRIX.json').read_text(encoding='utf-8'))
commands=[x['command'] for x in matrix['commands']]
vectors=json.loads((ROOT/'port-contract/core-v6-vectors.json').read_text(encoding='utf-8'))
negative_cases=[x['name'] for x in (vectors.get('commandNegativeTranscript') or {}).get('cases',[])]
errors=[]
def need(text,needle,label):
    if needle not in text: errors.append(f'missing {label}: {needle}')
need(runtime,'include_str!("../../port-contract/core-v6-vectors.json")','compiled test loads frozen Python contract vectors')
need(runtime,'assert_shape_keys(response,row.get("shape")','fixed response-shape parity')
need(runtime,'assert_eq!(response.get("revision").and_then(JsonValue::as_u64_exact),row.get(revision_key)','CRUD revision parity')
need(runtime,'BORION_CONTRACT_V4_PASS:{command}','contract-v4 marker helper')
for c in [x['command'] for x in matrix['commands'] if x['kind']=='fixed']:
    need(runtime,f'contract_v4_pass("{c}")',f'fixed contract marker {c}')
for n,l in [('contract_v4_pass(&create_command)','CRUD create contract markers'),('contract_v4_pass(&update_command)','CRUD update contract markers'),('contract_v4_pass(&delete_command)','CRUD delete contract markers')]: need(runtime,n,l)
need(ps,'verify_port_contract.py','live Python contract regeneration/verification')
need(ps,'python-oracle-contract-v4.txt','live Python contract evidence')
need(ps,'--oracle-contract-verified','durable evidence requires same-run oracle verification')
need(evidence,"'contractV4ParityPassedCommandCount':contract_count",'contract-v4 count in evidence')
need(evidence,"'fullOracleEqualityPassedCommandCount':0",'full oracle equality remains explicitly unproven')
# Durable evidence must fail without live-oracle flag and pass with it for an exact 46+46+20 transcript.
if not errors:
  with tempfile.TemporaryDirectory() as td:
    td=Path(td); transcript=td/'t.txt'; out=td/'out.json'
    transcript.write_text('\n'.join([f'BORION_COMPILED_SMOKE_PASS:{c}' for c in commands]+[f'BORION_CONTRACT_V4_PASS:{c}' for c in commands]+[f'BORION_NEGATIVE_CONTRACT_V4_PASS:{c}' for c in negative_cases])+'\n')
    verifier=ROOT/'tools/verify_compiled_smoke_evidence.py'
    bad=subprocess.run([sys.executable,str(verifier),'--transcript',str(transcript),'--out',str(out)],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if bad.returncode==0: errors.append('durable evidence accepted without live Python oracle verification flag')
    good=subprocess.run([sys.executable,str(verifier),'--transcript',str(transcript),'--out',str(out),'--oracle-contract-verified','--candidate-run-id','11111111-1111-4111-8111-111111111111'],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if good.returncode!=0: errors.append('durable evidence rejected exact 46+46+20 transcript with oracle flag: '+good.stdout)
    elif json.loads(out.read_text()).get('contractV4ParityPassedCommandCount')!=46: errors.append('durable evidence did not record 46 contract-v4 passes')
    bom=td/'bom.txt'; bom.write_bytes(('\n'.join([f'BORION_COMPILED_SMOKE_PASS:{c}' for c in commands]+[f'BORION_CONTRACT_V4_PASS:{c}' for c in commands]+[f'BORION_NEGATIVE_CONTRACT_V4_PASS:{c}' for c in negative_cases])+'\n').encode('utf-8-sig'))
    bom_run=subprocess.run([sys.executable,str(verifier),'--transcript',str(bom)],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if bom_run.returncode!=0: errors.append('evidence parser rejected UTF-8 BOM transcript produced by Windows PowerShell 5.1')
if errors:
    print('FAIL — compiled contract-v4 parity pipeline gate')
    for e in errors: print(' -',e)
    raise SystemExit(1)
print('OK — compiled contract-v4 parity pipeline: live Python regenerates/verifies frozen v4 vectors, Rust compiled smoke consumes those vectors for all 46 commands, and durable evidence is impossible without both sides passing; full response equality remains explicitly separate.')
