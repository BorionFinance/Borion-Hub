#!/usr/bin/env python3
from __future__ import annotations
import json,subprocess,sys,tempfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/windows_acceptance_evidence.py'; RID='11111111-1111-4111-8111-111111111111'
with tempfile.TemporaryDirectory(prefix='borion-v65-') as td:
 td=Path(td); ledger=td/'windows-acceptance-results.json'; c=td/'signed-candidate.json'; m=td/'machine-build-evidence.json'; inside=td/'WIN-01-proof.txt'; exe='a'*64; ins='b'*64; h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 c.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'sameSignerCertificate':True,'trustedTimestampPresent':True,'signerCertificateThumbprint':'AA','exe':{'sha256':exe,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':ins,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}})); m.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'signedCandidateEvidenceSha256':h(c),'app':{'sha256':exe,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':ins,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}})); inside.write_text('inside')
 run=lambda args: subprocess.run([sys.executable,str(TOOL),*args],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if run(['init','--out',str(td/'wrong-ledger.json')]).returncode==0: raise SystemExit('FAIL — V65 accepted non-final ledger filename')
 if run(['init','--out',str(ledger)]).returncode: raise SystemExit('FAIL — V65 rejected correct final ledger filename')
 if run(['bind-candidate','--ledger',str(ledger),'--candidate-build',str(c),'--machine-evidence',str(m)]).returncode: raise SystemExit('FAIL — V65 rejected coherent same-root candidate/machine evidence')
 outside=td.parent/(td.name+'-outside-WIN-01.txt'); outside.write_text('outside')
 try:
  if run(['record','--ledger',str(ledger),'--id','WIN-01','--status','passed','--evidence',str(outside)]).returncode==0: raise SystemExit('FAIL — V65 accepted passed evidence outside final root')
  if run(['record','--ledger',str(ledger),'--id','WIN-01','--status','passed','--evidence',str(inside)]).returncode: raise SystemExit('FAIL — V65 rejected passed evidence inside final root')
 finally: outside.unlink(missing_ok=True)
print('OK — V65 Windows ledger/candidate/machine/pass evidence remain confined to the exact final evidence root and final filenames.')
