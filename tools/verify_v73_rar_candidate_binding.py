#!/usr/bin/env python3
from __future__ import annotations
import hashlib,json,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/seal_rar_acceptance.py'; RID='11111111-1111-4111-8111-111111111111'; EXE='a'*64
with tempfile.TemporaryDirectory(prefix='borion-v73-') as td:
 td=Path(td); ev=td/'final';ev.mkdir();src=td/'src';src.mkdir();signed=ev/'signed-candidate.json'; signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'exe':{'sha256':EXE}}))
 r4=src/'a.rar';r5=src/'b.rar';be=src/'backend';r4.write_bytes(b'4');r5.write_bytes(b'5');be.write_bytes(b'b'); h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();raw=src/'raw.json';raw.write_text(json.dumps({'ok':True,'reportVersion':1,'fixtures':[{'fixture':'RAR4','compressedMemberCount':1,'fileSha256':h(r4)},{'fixture':'RAR5','compressedMemberCount':1,'fileSha256':h(r5)}]}))
 args=[sys.executable,str(TOOL),'--signed-candidate',str(signed),'--raw-report',str(raw),'--rar4',str(r4),'--rar5',str(r5),'--backend',str(be),'--backend-version','1','--license-id','L','--redistribution-approved','--evidence-dir',str(ev)]
 q=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if q.returncode: raise SystemExit('FAIL — V73 candidate-bound RAR sealing rejected: '+q.stdout)
 rr=json.loads((ev/'rar-compressed-evidence.json').read_text()); lic=json.loads((ev/'rar-backend-license.json').read_text())
 if rr.get('reportVersion')!=5 or lic.get('evidenceVersion')!=3 or rr.get('candidateRunId')!=RID or lic.get('candidateExeSha256')!=EXE: raise SystemExit('FAIL — V73 RAR candidate binding fields missing')
print('OK — V73 RAR raw/fixtures/backend/license evidence is sealed into the final root and bound to the exact signed candidateRunId/EXE.')
