#!/usr/bin/env python3
from __future__ import annotations
import hashlib,json,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/bind_real_migration_source.py'; RID='11111111-1111-4111-8111-111111111111'; EXE='a'*64
with tempfile.TemporaryDirectory(prefix='borion-v74-') as td:
 td=Path(td); ev=td/'final';ev.mkdir();src=td/'anon.json';src.write_text('{"x":1}');h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();digest=h(src);auth='c'*64
 signed=ev/'signed-candidate.json';signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'exe':{'sha256':EXE}}));py=ev/'real-migration-before-after.json';rs=ev/'real-migration-rust-final.json';out=ev/'real-migration-source-binding.json'
 py.write_text(json.dumps({'ok':True,'privacy':{'rawFinancialValuesIncluded':False},'source':{'fileSha256':digest,'authorityCanonicalSha256':auth}}));rs.write_text(json.dumps({'ok':True,'compiledRustRuntime':True,'candidateRunId':'22222222-2222-4222-8222-222222222222','candidateExeSha256':EXE,'source':{'fileSha256':digest,'authorityCanonicalSha256':auth}}))
 base=[sys.executable,str(TOOL),'--signed-candidate',str(signed),'--source',str(src),'--python-report',str(py),'--rust-report',str(rs),'--out',str(out)]
 q=subprocess.run(base,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if q.returncode==0: raise SystemExit('FAIL — V74 accepted Rust migration report from another candidateRunId')
 rs.write_text(json.dumps({'ok':True,'compiledRustRuntime':True,'candidateRunId':RID,'candidateExeSha256':EXE,'source':{'fileSha256':digest,'authorityCanonicalSha256':auth}}))
 q=subprocess.run(base,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if q.returncode: raise SystemExit('FAIL — V74 rejected exact candidate-bound Rust migration report: '+q.stdout)
 b=json.loads(out.read_text())
 if b.get('evidenceVersion')!=4 or b.get('candidateRunId')!=RID or b.get('candidateExeSha256')!=EXE: raise SystemExit('FAIL — V74 migration binding fields missing')
print('OK — V74 real migration proof cannot be borrowed from another compiled candidate; Rust report/source binding is exact-run/EXE bound.')
