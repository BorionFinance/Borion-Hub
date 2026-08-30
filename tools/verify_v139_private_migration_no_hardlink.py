#!/usr/bin/env python3
"""V139: private migration source must be a single-link file, not a hardlink alias."""
import hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/bind_real_migration_source.py'; RID='11111111-1111-4111-8111-111111111111'; EXE='a'*64
with tempfile.TemporaryDirectory(prefix='borion-v139-') as td:
    base=Path(td); ev=base/'final'; ev.mkdir(); signed=ev/'signed-candidate.json'; signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'exe':{'sha256':EXE}}),encoding='utf-8')
    src=base/'private.json'; src.write_text('{"anonymized":true}',encoding='utf-8'); alias=base/'private-alias.json'; os.link(src,alias)
    digest=hashlib.sha256(src.read_bytes()).hexdigest(); auth='c'*64
    py=ev/'real-migration-before-after.json'; rs=ev/'real-migration-rust-final.json'
    py.write_text(json.dumps({'ok':True,'privacy':{'rawFinancialValuesIncluded':False},'source':{'fileSha256':digest,'authorityCanonicalSha256':auth}}),encoding='utf-8')
    rs.write_text(json.dumps({'ok':True,'compiledRustRuntime':True,'candidateRunId':RID,'candidateExeSha256':EXE,'source':{'fileSha256':digest,'authorityCanonicalSha256':auth}}),encoding='utf-8')
    out=ev/'real-migration-source-binding.json'
    q=subprocess.run([sys.executable,str(TOOL),'--signed-candidate',str(signed),'--source',str(src),'--python-report',str(py),'--rust-report',str(rs),'--out',str(out)],capture_output=True,text=True)
    if q.returncode==0 or 'must not be hardlinked' not in (q.stdout+q.stderr): raise SystemExit('FAIL — V139 accepted a hardlinked private migration source')
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
if 'real migration bound source must not be hardlinked' not in final: raise SystemExit('FAIL — V139 final gate does not recheck private-source hardlink identity')
print('OK — V139 private real-migration input must remain one unique single-link file; hardlink aliases are rejected at bind and final verification.')
