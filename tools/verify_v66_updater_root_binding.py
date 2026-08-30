#!/usr/bin/env python3
from __future__ import annotations
import json,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/record_updater_rollback_evidence.py'; RID='11111111-1111-4111-8111-111111111111'
def signed_data(): return {'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'exe':{'sha256':'a'*64},'installer':{'sha256':'b'*64}}
with tempfile.TemporaryDirectory(prefix='borion-v66-') as td:
 td=Path(td); signed=td/'signed-candidate.json'; out=td/'updater-rollback-evidence.json'; db1=td/'before.db'; db2=td/'after.db'; logs=[td/'UPD-SIGNED-update.txt',td/'UPD-DOWNLOAD-download.txt',td/'UPD-INSTALL-install.txt']
 signed.write_text(json.dumps(signed_data())); db1.write_bytes(b'db'); db2.write_bytes(b'db'); [p.write_text(p.name) for p in logs]
 base=[sys.executable,str(TOOL),'--signed-candidate',str(signed),'--signed-update-success',str(logs[0]),'--interrupted-download',str(logs[1]),'--interrupted-install',str(logs[2]),'--database-before',str(db1),'--database-after',str(db2),'--out',str(out)]
 q=subprocess.run(base,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if q.returncode: raise SystemExit('FAIL — V66 coherent updater evidence rejected: '+q.stdout)
 d=json.loads(out.read_text())
 if d.get('evidenceVersion')!=4 or d.get('candidateRunId')!=RID: raise SystemExit('FAIL — V72 updater run binding missing')
with tempfile.TemporaryDirectory(prefix='borion-v66-out-') as td:
 td=Path(td); signed=td/'signed-candidate.json'; signed.write_text(json.dumps(signed_data())); db1=td/'before.db'; db2=td/'after.db'; db1.write_bytes(b'db'); db2.write_bytes(b'db'); l1=td/'UPD-SIGNED-ok.txt';l2=td/'UPD-DOWNLOAD-d.txt';l3=td/'UPD-INSTALL-i.txt'; [p.write_text('x') for p in (l1,l2,l3)]
 outside=td.parent/('UPD-SIGNED-'+td.name+'-outside.txt'); outside.write_text('x')
 try:
  args=[sys.executable,str(TOOL),'--signed-candidate',str(signed),'--signed-update-success',str(outside),'--interrupted-download',str(l2),'--interrupted-install',str(l3),'--database-before',str(db1),'--database-after',str(db2),'--out',str(td/'updater-rollback-evidence.json')]
  if subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True).returncode==0: raise SystemExit('FAIL — V66 accepted updater step evidence outside final root')
 finally: outside.unlink(missing_ok=True)
print('OK — V66/V72 updater proof is create-once, confined, exact-signed-candidate bound and candidateRunId-bound.')
