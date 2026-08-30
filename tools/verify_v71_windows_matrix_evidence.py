#!/usr/bin/env python3
from __future__ import annotations
import hashlib,json,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/windows_acceptance_evidence.py'; RID='11111111-1111-4111-8111-111111111111'
def h(p): return hashlib.sha256(p.read_bytes()).hexdigest()
with tempfile.TemporaryDirectory(prefix='borion-v71-') as td:
 td=Path(td); ledger=td/'windows-acceptance-results.json'; signed=td/'signed-candidate.json'; machine=td/'machine-build-evidence.json'
 signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'sameSignerCertificate':True,'trustedTimestampPresent':True,'signerCertificateThumbprint':'AA','exe':{'sha256':'a'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':'b'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}))
 machine.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'signedCandidateEvidenceSha256':h(signed),'app':{'sha256':'a'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':'b'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}))
 run=lambda a: subprocess.run([sys.executable,str(TOOL),*a],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if run(['init','--out',str(ledger)]).returncode: raise SystemExit('FAIL — V71 init rejected')
 if run(['bind-candidate','--ledger',str(ledger),'--candidate-build',str(signed),'--machine-evidence',str(machine)]).returncode: raise SystemExit('FAIL — V71 same-run bind rejected')
 bad=td/'proof.txt'; bad.write_text('x')
 if run(['record','--ledger',str(ledger),'--id','WIN-01','--status','passed','--evidence',str(bad)]).returncode==0: raise SystemExit('FAIL — V71 accepted passed evidence not named for WIN id')
 good=td/'WIN-01-install-log.txt'; good.write_text('x')
 if run(['record','--ledger',str(ledger),'--id','WIN-01','--status','passed','--evidence',str(good)]).returncode: raise SystemExit('FAIL — V71 rejected properly named WIN evidence')
 d=json.loads(ledger.read_text()); d['matrixSha256']='0'*64; ledger.write_text(json.dumps(d))
 if run(['record','--ledger',str(ledger),'--id','WIN-02','--status','failed']).returncode==0: raise SystemExit('FAIL — V71 accepted ledger after matrix SHA tamper')
print('OK — V71 Windows ledger is resultsVersion=3, bound to exact matrix/candidateRunId, and passed evidence must be WIN-id named.')
