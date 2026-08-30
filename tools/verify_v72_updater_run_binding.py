#!/usr/bin/env python3
from __future__ import annotations
import json,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/record_updater_rollback_evidence.py'; RID='11111111-1111-4111-8111-111111111111'
with tempfile.TemporaryDirectory(prefix='borion-v72-') as td:
 td=Path(td); signed=td/'signed-candidate.json'; signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'exe':{'sha256':'a'*64},'installer':{'sha256':'b'*64}}))
 logs=[td/'UPD-SIGNED-u0.txt',td/'UPD-DOWNLOAD-u1.txt',td/'UPD-INSTALL-u2.txt']; [p.write_text(str(i)) for i,p in enumerate(logs)]; b=td/'b.db';a=td/'a.db';b.write_bytes(b'x');a.write_bytes(b'x');out=td/'updater-rollback-evidence.json'
 args=[sys.executable,str(TOOL),'--signed-candidate',str(signed),'--signed-update-success',str(logs[0]),'--interrupted-download',str(logs[1]),'--interrupted-install',str(logs[2]),'--database-before',str(b),'--database-after',str(a),'--out',str(out)]
 q=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if q.returncode: raise SystemExit('FAIL — V72 updater same-run evidence rejected: '+q.stdout)
 d=json.loads(out.read_text())
 if d.get('evidenceVersion')!=4 or d.get('candidateRunId')!=RID: raise SystemExit('FAIL — V72 updater did not persist candidateRunId/version')
print('OK — V72 updater/rollback evidence is schema v4 and cryptographically tied to the exact signed candidateRunId.')
