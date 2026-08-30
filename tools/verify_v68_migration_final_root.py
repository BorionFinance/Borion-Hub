#!/usr/bin/env python3
from __future__ import annotations
import hashlib,importlib.util,json,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/bind_real_migration_source.py'; RID='11111111-1111-4111-8111-111111111111'; EXE='a'*64
with tempfile.TemporaryDirectory(prefix='borion-v68-') as td:
 td=Path(td); ev=td/'evidence';ev.mkdir();src=td/'private-anon.json';src.write_text('{"x":1}'); h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest(); digest=h(src); auth='c'*64
 signed=ev/'signed-candidate.json'; signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'exe':{'sha256':EXE}}))
 py=ev/'real-migration-before-after.json'; rs=ev/'real-migration-rust-final.json'; out=ev/'real-migration-source-binding.json'
 py.write_text(json.dumps({'ok':True,'privacy':{'rawFinancialValuesIncluded':False},'source':{'fileSha256':digest,'authorityCanonicalSha256':auth}})); rs.write_text(json.dumps({'ok':True,'compiledRustRuntime':True,'candidateRunId':RID,'candidateExeSha256':EXE,'source':{'fileSha256':digest,'authorityCanonicalSha256':auth}}))
 cmd=[sys.executable,str(TOOL),'--signed-candidate',str(signed),'--source',str(src),'--python-report',str(py),'--rust-report',str(rs),'--out',str(out)]
 q=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 if q.returncode: raise SystemExit('FAIL — V74 coherent final-root migration binding rejected: '+q.stdout)
 b=json.loads(out.read_text())
 if b.get('evidenceVersion')!=4 or b.get('candidateRunId')!=RID or Path(b.get('pythonReportPath','')).resolve()!=py.resolve() or Path(b.get('rustReportPath','')).resolve()!=rs.resolve(): raise SystemExit('FAIL — V74 report-path/run/version binding missing')
 spec=importlib.util.spec_from_file_location('frs',ROOT/'tools/final_release_status.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
 if not m.block_migration(ev)['ready']: raise SystemExit('FAIL — V74 pristine migration evidence rejected: '+str(m.block_migration(ev)['errors']))
 py.write_text(py.read_text()+' ')
 if m.block_migration(ev)['ready'] or not any('report binding hash changed' in e for e in m.block_migration(ev)['errors']): raise SystemExit('FAIL — migration report tamper not detected')
print('OK — V68/V74 migration binds exact final-root Python/Rust reports + private source + exact signed candidateRunId/EXE.')
