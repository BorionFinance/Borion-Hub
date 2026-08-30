#!/usr/bin/env python3
from __future__ import annotations
import json,subprocess,sys,tempfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/windows_acceptance_evidence.py'; RID='11111111-1111-4111-8111-111111111111'
s=TOOL.read_text(encoding='utf-8')
for t in ['passed Windows acceptance evidence is immutable','already has the identical passed evidence record']:
 if t not in s: raise SystemExit('FAIL — V56 passed-evidence immutability token missing '+t)
with tempfile.TemporaryDirectory(prefix='borion-v56-') as td:
 td=Path(td); ledger=td/'windows-acceptance-results.json';c=td/'signed-candidate.json';m=td/'machine-build-evidence.json';p1=td/'WIN-01-one.txt';p2=td/'WIN-01-two.txt'
 exe='a'*64;ins='b'*64; h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 c.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'sameSignerCertificate':True,'trustedTimestampPresent':True,'signerCertificateThumbprint':'AA','exe':{'sha256':exe,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':ins,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}),encoding='utf-8')
 m.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'signedCandidateEvidenceSha256':h(c),'app':{'sha256':exe,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':ins,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}),encoding='utf-8');p1.write_text('one');p2.write_text('two')
 subprocess.run([sys.executable,str(TOOL),'init','--out',str(ledger)],check=True,stdout=subprocess.PIPE,text=True)
 subprocess.run([sys.executable,str(TOOL),'bind-candidate','--ledger',str(ledger),'--candidate-build',str(c),'--machine-evidence',str(m)],check=True,stdout=subprocess.PIPE,text=True)
 cmd=[sys.executable,str(TOOL),'record','--ledger',str(ledger),'--id','WIN-01','--status','passed','--evidence',str(p1),'--note','proof']
 subprocess.run(cmd,check=True,stdout=subprocess.PIPE,text=True)
 q=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if q.returncode!=0: raise SystemExit('FAIL — V56 identical passed record retry rejected: '+q.stdout)
 for args in [[sys.executable,str(TOOL),'record','--ledger',str(ledger),'--id','WIN-01','--status','passed','--evidence',str(p2),'--note','proof'],[sys.executable,str(TOOL),'record','--ledger',str(ledger),'--id','WIN-01','--status','pending']]:
  q=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
  if q.returncode==0: raise SystemExit('FAIL — V56 allowed mutation/reset of an already passed acceptance item')
print('OK — V56 passed WIN evidence records remain immutable; identical retries are idempotent and replacements require a new ledger.')
