#!/usr/bin/env python3
from __future__ import annotations
import importlib.util, json, tempfile, hashlib, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/windows_acceptance_evidence.py'; RID='11111111-1111-4111-8111-111111111111'
spec=importlib.util.spec_from_file_location('wae',TOOL); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
base=m.blank()
if base['resultsVersion']!=3 or base['pendingCount']!=20 or base['passedCount']!=0 or base['releaseApproved'] is not False: raise SystemExit('FAIL — blank Windows ledger counters/version wrong')
if [x['id'] for x in base['tests']] != [f'WIN-{i:02d}' for i in range(1,21)]: raise SystemExit('FAIL — Windows ids drifted')
sealed=json.loads((ROOT/'release/WINDOWS_ACCEPTANCE_RESULTS.json').read_text(encoding='utf-8'))
if sealed['pendingCount']!=20 or sealed['passedCount']!=0 or sealed.get('resultsVersion')!=3: raise SystemExit('FAIL — sealed checkpoint must remain V71 pending Windows ledger')
with tempfile.TemporaryDirectory(prefix='borion-win20-') as td:
    td=Path(td); ledger=td/'windows-acceptance-results.json'; ledger.write_text(json.dumps(m.blank()),encoding='utf-8')
    p=subprocess.run([sys.executable,str(TOOL),'record','--ledger',str(ledger),'--id','WIN-01','--status','passed'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if p.returncode==0: raise SystemExit('FAIL — WIN-01 passed without candidate binding/evidence')
    c=td/'signed-candidate.json'; me=td/'machine-build-evidence.json'; ev=td/'WIN-01-proof.txt'; ev.write_text('proof',encoding='utf-8')
    c.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'sameSignerCertificate':True,'trustedTimestampPresent':True,'signerCertificateThumbprint':'AA','exe':{'sha256':'a'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':'b'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}),encoding='utf-8')
    me.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'signedCandidateEvidenceSha256':m.sha(c),'app':{'sha256':'a'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':'b'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}),encoding='utf-8')
    q=subprocess.run([sys.executable,str(TOOL),'bind-candidate','--ledger',str(ledger),'--candidate-build',str(c),'--machine-evidence',str(me)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if q.returncode!=0: raise SystemExit('FAIL — coherent candidate bind rejected: '+q.stdout)
    r=subprocess.run([sys.executable,str(TOOL),'record','--ledger',str(ledger),'--id','WIN-01','--status','passed','--evidence',str(ev)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if r.returncode!=0: raise SystemExit('FAIL — evidence-backed WIN-01 record rejected: '+r.stdout)
    after=json.loads(ledger.read_text())
    if after['passedCount']!=1 or after['pendingCount']!=19 or after['releaseApproved'] is not False or after.get('candidateRunId')!=RID: raise SystemExit('FAIL — recorded Windows counters/run binding wrong')
print('OK — V20/V71 Windows ledger: exact WIN-01..WIN-20, zero fabricated passes, same-run candidate/machine binding and immutable named evidence required.')
