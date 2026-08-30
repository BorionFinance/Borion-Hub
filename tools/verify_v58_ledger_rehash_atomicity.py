#!/usr/bin/env python3
from __future__ import annotations
import json,subprocess,sys,tempfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/windows_acceptance_evidence.py'; RID='11111111-1111-4111-8111-111111111111'
s=TOOL.read_text(encoding='utf-8')
for token in ['replace_json_atomic','validate_immutable_state','candidateBuildEvidencePath','machineEvidencePath','changed after it was recorded']:
 if token not in s: raise SystemExit('FAIL — V58 immutable-state/atomic-write token missing: '+token)
with tempfile.TemporaryDirectory(prefix='borion-v58-') as td:
 td=Path(td); ledger=td/'windows-acceptance-results.json'; c=td/'signed-candidate.json'; m=td/'machine-build-evidence.json'; p=td/'WIN-01-proof.txt'; exe='a'*64; ins='b'*64; h=lambda x:hashlib.sha256(x.read_bytes()).hexdigest()
 c.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'sameSignerCertificate':True,'trustedTimestampPresent':True,'signerCertificateThumbprint':'AA','exe':{'sha256':exe,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':ins,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}),encoding='utf-8')
 m.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'signedCandidateEvidenceSha256':h(c),'app':{'sha256':exe,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':ins,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}),encoding='utf-8'); p.write_text('proof',encoding='utf-8')
 def run(args,ok=True):
  q=subprocess.run([sys.executable,str(TOOL),*args],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
  if ok and q.returncode: raise SystemExit('FAIL — V58 setup rejected: '+q.stdout)
  return q
 run(['init','--out',str(ledger)]); run(['bind-candidate','--ledger',str(ledger),'--candidate-build',str(c),'--machine-evidence',str(m)]); run(['record','--ledger',str(ledger),'--id','WIN-01','--status','passed','--evidence',str(p)])
 frozen=ledger.read_bytes(); p.write_text('tampered',encoding='utf-8')
 q=run(['record','--ledger',str(ledger),'--id','WIN-02','--status','failed','--note','x'],ok=False)
 if q.returncode==0: raise SystemExit('FAIL — V58 allowed mutation after prior passed evidence was tampered')
 if ledger.read_bytes()!=frozen: raise SystemExit('FAIL — V58 tamper rejection changed ledger bytes')
print('OK — V58 re-hashes bound/passed evidence before mutation and uses atomic ledger replacement.')
