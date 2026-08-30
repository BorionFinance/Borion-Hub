#!/usr/bin/env python3
from __future__ import annotations
import hashlib,importlib.util,json,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/seal_rar_acceptance.py'; RID='11111111-1111-4111-8111-111111111111'
with tempfile.TemporaryDirectory(prefix='borion-v67-') as td:
 td=Path(td); src=td/'src'; src.mkdir(); r4=src/'a.rar';r5=src/'b.rar';be=src/'backend.bin';r4.write_bytes(b'r4');r5.write_bytes(b'r5');be.write_bytes(b'backend')
 h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest(); raw=src/'raw.json'; raw.write_text(json.dumps({'ok':True,'reportVersion':1,'fixtures':[{'fixture':'RAR4','compressedMemberCount':1,'fileSha256':h(r4)},{'fixture':'RAR5','compressedMemberCount':2,'fileSha256':h(r5)}],'privacy':{'rawFinancialValuesIncluded':False}}))
 ev=td/'evidence'; ev.mkdir(); signed=ev/'signed-candidate.json'; signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'exe':{'sha256':'a'*64}}))
 args=[sys.executable,str(TOOL),'--signed-candidate',str(signed),'--raw-report',str(raw),'--rar4',str(r4),'--rar5',str(r5),'--backend',str(be),'--backend-version','1.0','--license-id','TEST','--redistribution-approved','--evidence-dir',str(ev)]
 q=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if q.returncode: raise SystemExit('FAIL — V67 coherent RAR sealing rejected: '+q.stdout)
 sealed=json.loads((ev/'rar-compressed-evidence.json').read_text()); rawcopy=ev/'rar-compressed-raw-report.json'
 if sealed.get('reportVersion')!=5 or sealed.get('rawReportSha256')!=h(rawcopy) or sealed.get('candidateRunId')!=RID: raise SystemExit('FAIL — V73 raw/candidate verifier binding missing')
 spec=importlib.util.spec_from_file_location('frs',ROOT/'tools/final_release_status.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
 if not m.block_rar(ev)['ready']: raise SystemExit('FAIL — V73 pristine sealed RAR evidence rejected: '+str(m.block_rar(ev)['errors']))
 rawcopy.write_text('{}')
 if m.block_rar(ev)['ready'] or not any('raw' in e.lower() for e in m.block_rar(ev)['errors']): raise SystemExit('FAIL — V67 raw verifier-report tamper not rejected')
print('OK — V67/V73 RAR acceptance seals raw verifier + fixtures/backend and binds them to the exact signed candidateRunId.')
