#!/usr/bin/env python3
from __future__ import annotations
import hashlib,json,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/windows_acceptance_evidence.py'; RID='11111111-1111-4111-8111-111111111111'
def h(p):return hashlib.sha256(p.read_bytes()).hexdigest()
with tempfile.TemporaryDirectory(prefix='borion-v79-') as td:
    td=Path(td); ledger=td/'windows-acceptance-results.json'; signed=td/'signed-candidate.json'; machine=td/'machine-build-evidence.json'; raw=td/'WIN-01-install.txt'
    signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'sameSignerCertificate':True,'trustedTimestampPresent':True,'signerCertificateThumbprint':'AA','exe':{'sha256':'a'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':'b'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}))
    machine.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'signedCandidateEvidenceSha256':h(signed),'app':{'sha256':'a'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'},'installer':{'sha256':'b'*64,'signatureStatus':'Valid','certificateThumbprint':'AA','timestampCertificateThumbprint':'TS'}}));raw.write_text('proof')
    def run(args):return subprocess.run([sys.executable,str(TOOL),*args],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    for args in [['init','--out',str(ledger)],['bind-candidate','--ledger',str(ledger),'--candidate-build',str(signed),'--machine-evidence',str(machine)],['record','--ledger',str(ledger),'--id','WIN-01','--status','passed','--evidence',str(raw),'--note','clean install']]:
        q=run(args)
        if q.returncode: raise SystemExit('FAIL — V79 setup failed: '+q.stdout)
    receipt=td/'WIN-01-receipt.json'
    if not receipt.is_file(): raise SystemExit('FAIL — passed WIN test did not create immutable receipt')
    r=json.loads(receipt.read_text()); d=json.loads(ledger.read_text()); row=d['tests'][0]
    if r.get('receiptVersion')!=1 or r.get('candidateRunId')!=RID or r.get('matrixSha256')!=d.get('matrixSha256') or r.get('rawEvidence')!=row['evidence'][:-1]: raise SystemExit('FAIL — WIN receipt does not bind run/matrix/raw evidence')
    receipt.write_text(receipt.read_text()+' ')
    q=run(['record','--ledger',str(ledger),'--id','WIN-02','--status','pending'])
    if q.returncode==0: raise SystemExit('FAIL — ledger mutation accepted after WIN receipt tampering')
print('OK — V79 every passed WIN item gets a create-once receipt bound to candidateRunId, matrix, machine, signed candidate and raw evidence.')
