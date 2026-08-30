#!/usr/bin/env python3
from __future__ import annotations
import json, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
smoke=(ROOT/'release/windows/run_compiled_command_smoke.ps1').read_text(encoding='utf-8')
if build.index("$candidateRunId=[guid]::NewGuid().ToString('D')") > build.index('run_compiled_command_smoke.ps1'):
    raise SystemExit('FAIL — candidateRunId is still created after compiled smoke')
for token in ['-CandidateRunId $candidateRunId','--candidate-run-id $CandidateRunId']:
    if token not in build+smoke: raise SystemExit('FAIL — V75 run-lineage token missing: '+token)
with tempfile.TemporaryDirectory(prefix='borion-v75-') as td:
    td=Path(td); t=td/'transcript.txt'; out=td/'compiled-command-smoke.json'
    matrix=json.loads((ROOT/'release/NATIVE_PORT_MATRIX.json').read_text())
    vectors=json.loads((ROOT/'port-contract/core-v6-vectors.json').read_text())
    commands=[x['command'] for x in matrix['commands']]
    neg=[x['name'] for x in vectors['commandNegativeTranscript']['cases']]
    t.write_text('\n'.join([f'BORION_COMPILED_SMOKE_PASS:{c}' for c in commands]+[f'BORION_CONTRACT_V4_PASS:{c}' for c in commands]+[f'BORION_NEGATIVE_CONTRACT_V4_PASS:{n}' for n in neg])+'\n')
    tool=ROOT/'tools/verify_compiled_smoke_evidence.py'
    bad=subprocess.run([sys.executable,str(tool),'--transcript',str(t),'--out',str(out),'--oracle-contract-verified'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if bad.returncode==0: raise SystemExit('FAIL — durable compiled evidence accepted without candidateRunId')
    rid='11111111-1111-4111-8111-111111111111'
    good=subprocess.run([sys.executable,str(tool),'--transcript',str(t),'--out',str(out),'--oracle-contract-verified','--candidate-run-id',rid],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if good.returncode: raise SystemExit('FAIL — valid same-run compiled evidence rejected: '+good.stdout)
    if json.loads(out.read_text()).get('candidateRunId')!=rid: raise SystemExit('FAIL — candidateRunId not persisted in compiled evidence')
print('OK — V75 candidateRunId is created before compiled execution and is mandatory in durable compiled-smoke evidence.')
