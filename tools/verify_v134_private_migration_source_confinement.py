#!/usr/bin/env python3
"""V134: real anonymized migration source must stay private/outside the final evidence root."""
from __future__ import annotations
import hashlib,json,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/bind_real_migration_source.py'; RID='11111111-1111-4111-8111-111111111111'; EXE='a'*64
def setup(base):
 ev=base/'final'; ev.mkdir(); signed=ev/'signed-candidate.json'; signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'exe':{'sha256':EXE}})); return ev,signed
def reports(ev,src):
 d=hashlib.sha256(src.read_bytes()).hexdigest(); auth='c'*64; py=ev/'real-migration-before-after.json'; rs=ev/'real-migration-rust-final.json'; py.write_text(json.dumps({'ok':True,'privacy':{'rawFinancialValuesIncluded':False},'source':{'fileSha256':d,'authorityCanonicalSha256':auth}})); rs.write_text(json.dumps({'ok':True,'compiledRustRuntime':True,'candidateRunId':RID,'candidateExeSha256':EXE,'source':{'fileSha256':d,'authorityCanonicalSha256':auth}})); return py,rs
def call(signed,src,py,rs,out): return subprocess.run([sys.executable,str(TOOL),'--signed-candidate',str(signed),'--source',str(src),'--python-report',str(py),'--rust-report',str(rs),'--out',str(out)],capture_output=True,text=True)
with tempfile.TemporaryDirectory(prefix='borion-v134-') as td:
 base=Path(td); ev,signed=setup(base); inside=ev/'PRIVATE-REAL-BACKUP.json'; inside.write_text('{"x":1}'); py,rs=reports(ev,inside); out=ev/'real-migration-source-binding.json'; q=call(signed,inside,py,rs,out)
 if q.returncode==0 or 'must stay outside the final evidence root' not in (q.stdout+q.stderr): raise SystemExit('FAIL — V134 accepted private migration source inside final evidence root')
 inside.unlink(); external=base/'private-anonymized.json'; external.write_text('{"x":1}'); d=hashlib.sha256(external.read_bytes()).hexdigest(); auth='c'*64; py.write_text(json.dumps({'ok':True,'privacy':{'rawFinancialValuesIncluded':False},'source':{'fileSha256':d,'authorityCanonicalSha256':auth}})); rs.write_text(json.dumps({'ok':True,'compiledRustRuntime':True,'candidateRunId':RID,'candidateExeSha256':EXE,'source':{'fileSha256':d,'authorityCanonicalSha256':auth}})); q=call(signed,external,py,rs,out)
 if q.returncode!=0: raise SystemExit('FAIL — V134 rejected external private anonymized source: '+q.stdout+q.stderr)
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['private migration source is inside final evidence root','real migration bound source must be a regular non-link private file']:
 if token not in final: raise SystemExit('FAIL — V134 final privacy token missing: '+token)
print('OK — V134 migration privacy boundary: raw anonymized source is re-hashed but must remain a regular private file outside the closure-sealed final evidence root.')
