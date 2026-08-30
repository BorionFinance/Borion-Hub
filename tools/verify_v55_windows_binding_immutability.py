#!/usr/bin/env python3
from __future__ import annotations
import json,subprocess,sys,tempfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/windows_acceptance_evidence.py'; RID='11111111-1111-4111-8111-111111111111'
s=TOOL.read_text(encoding='utf-8')
for t in ['cannot rebind Windows acceptance after any test has been recorded','current_binding==new_binding','non_pending=any']:
 if t not in s: raise SystemExit('FAIL — V55 binding immutability token missing '+t)
with tempfile.TemporaryDirectory(prefix='borion-v55-') as td:
 td=Path(td); ledger=td/'windows-acceptance-results.json'; c=td/'signed-candidate.json'; m=td/'machine-build-evidence.json'
 subprocess.run([sys.executable,str(TOOL),'init','--out',str(ledger)],check=True,stdout=subprocess.PIPE,text=True)
 def h(p): return hashlib.sha256(p.read_bytes()).hexdigest()
 def write_candidate(exe,ins):
  c.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'sameSignerCertificate':True,'trustedTimestampPresent':True,'signerCertificateThumbprint':'AA','exe':{'sha256':exe,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':ins,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}),encoding='utf-8')
  m.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'signedCandidateEvidenceSha256':h(c),'app':{'sha256':exe,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':ins,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}),encoding='utf-8')
 exe1,ins1='a'*64,'b'*64; write_candidate(exe1,ins1); original_c=c.read_bytes(); original_m=m.read_bytes()
 subprocess.run([sys.executable,str(TOOL),'bind-candidate','--ledger',str(ledger),'--candidate-build',str(c),'--machine-evidence',str(m)],check=True,stdout=subprocess.PIPE,text=True)
 proof=td/'WIN-01-proof.txt';proof.write_text('proof',encoding='utf-8')
 subprocess.run([sys.executable,str(TOOL),'record','--ledger',str(ledger),'--id','WIN-01','--status','passed','--evidence',str(proof)],check=True,stdout=subprocess.PIPE,text=True)
 write_candidate('c'*64,'d'*64)
 q=subprocess.run([sys.executable,str(TOOL),'bind-candidate','--ledger',str(ledger),'--candidate-build',str(c),'--machine-evidence',str(m)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if q.returncode==0: raise SystemExit('FAIL — V55 allowed rebinding after recorded acceptance evidence')
 c.write_bytes(original_c); m.write_bytes(original_m)
 q=subprocess.run([sys.executable,str(TOOL),'bind-candidate','--ledger',str(ledger),'--candidate-build',str(c),'--machine-evidence',str(m)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if q.returncode!=0: raise SystemExit('FAIL — V55 same-binding idempotent retry rejected: '+q.stdout)
print('OK — V55 Windows acceptance binding remains immutable after evidence recording; only an identical same-run binding is idempotent.')
