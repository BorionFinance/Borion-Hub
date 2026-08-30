#!/usr/bin/env python3
from __future__ import annotations
import json,subprocess,sys,tempfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; RID='11111111-1111-4111-8111-111111111111'; EXE='a'*64
for rel,token in [('tools/record_updater_rollback_evidence.py',"open('x'"),('tools/bind_real_migration_source.py',"open('x'"),('tools/seal_rar_acceptance.py',"open('xb'")]:
 s=(ROOT/rel).read_text(encoding='utf-8')
 if token not in s or 'refusing overwrite' not in s: raise SystemExit('FAIL — V60 no-clobber guard missing in '+rel)
with tempfile.TemporaryDirectory(prefix='borion-v60-evidence-') as td, tempfile.TemporaryDirectory(prefix='borion-v60-private-') as private_td:
 td=Path(td); src=Path(private_td)/'source.json'; py=td/'real-migration-before-after.json'; rs=td/'real-migration-rust-final.json'; out=td/'real-migration-source-binding.json'; signed=td/'signed-candidate.json'; src.write_text('{"x":1}',encoding='utf-8')
 h=hashlib.sha256(src.read_bytes()).hexdigest(); auth='c'*64
 signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'exe':{'sha256':EXE}}),encoding='utf-8')
 py.write_text(json.dumps({'ok':True,'privacy':{'rawFinancialValuesIncluded':False},'source':{'fileSha256':h,'authorityCanonicalSha256':auth}}),encoding='utf-8')
 rs.write_text(json.dumps({'ok':True,'compiledRustRuntime':True,'candidateRunId':RID,'candidateExeSha256':EXE,'source':{'fileSha256':h,'authorityCanonicalSha256':auth}}),encoding='utf-8')
 cmd=[sys.executable,str(ROOT/'tools/bind_real_migration_source.py'),'--signed-candidate',str(signed),'--source',str(src),'--python-report',str(py),'--rust-report',str(rs),'--out',str(out)]
 subprocess.run(cmd,check=True,stdout=subprocess.PIPE,text=True); frozen=out.read_bytes()
 q=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if q.returncode==0 or out.read_bytes()!=frozen: raise SystemExit('FAIL — V60 migration binding could be overwritten')
print('OK — V60 RAR/updater/migration final evidence writers remain create-once/no-clobber under run-bound schemas.')
