#!/usr/bin/env python3
from __future__ import annotations
import argparse,hashlib,json,os,uuid
from pathlib import Path

def sha(p:Path)->str:
 h=hashlib.sha256()
 with p.open('rb') as f:
  for c in iter(lambda:f.read(1024*1024),b''): h.update(c)
 return h.hexdigest()
def run_id(v)->str:
 try:return str(uuid.UUID(str(v)))
 except Exception:raise SystemExit('FAIL — signed candidate candidateRunId invalid')
def write_new_json(p:Path,data:dict)->None:
 p.parent.mkdir(parents=True,exist_ok=True)
 try:
  with p.open('x',encoding='utf-8',newline='\n') as f:
   f.write(json.dumps(data,ensure_ascii=False,indent=2)+'\n'); f.flush(); os.fsync(f.fileno())
 except FileExistsError:
  raise SystemExit(f'FAIL — migration binding output already exists; refusing overwrite: {p}')
def main()->int:
 ap=argparse.ArgumentParser(); ap.add_argument('--signed-candidate',type=Path,required=True); ap.add_argument('--source',type=Path,required=True); ap.add_argument('--python-report',type=Path,required=True); ap.add_argument('--rust-report',type=Path,required=True); ap.add_argument('--out',type=Path,required=True); a=ap.parse_args()
 out=a.out.resolve(); root=out.parent
 if (root/'release-evidence-manifest.json').exists(): raise SystemExit('FAIL — final evidence root is already closure-sealed; migration evidence mutation is forbidden')
 if out.name!='real-migration-source-binding.json': raise SystemExit('FAIL — migration binding output must be final-root real-migration-source-binding.json')
 signed=a.signed_candidate.resolve()
 if signed!=root/'signed-candidate.json' or not signed.is_file(): raise SystemExit('FAIL — migration binding must use exact final-root signed-candidate.json')
 cand=json.loads(signed.read_text(encoding='utf-8-sig')); exe=(cand.get('exe') or {}).get('sha256')
 if cand.get('evidenceVersion')!=3 or cand.get('status')!='signed-candidate-not-release' or cand.get('finalRootAssembled') is not True or not exe: raise SystemExit('FAIL — final-root signed candidate evidence invalid')
 rid=run_id(cand.get('candidateRunId'))
 py_path=a.python_report.resolve(); rs_path=a.rust_report.resolve()
 if py_path!=root/'real-migration-before-after.json': raise SystemExit('FAIL — Python migration report must be final-root real-migration-before-after.json')
 if rs_path!=root/'real-migration-rust-final.json': raise SystemExit('FAIL — Rust migration report must be final-root real-migration-rust-final.json')
 for label,p in [('Python',py_path),('Rust',rs_path)]:
  if not p.is_file(): raise SystemExit(f'FAIL — {label} migration report missing: {p}')
 source_input=a.source
 if source_input.is_symlink(): raise SystemExit('FAIL — migration source must be a regular non-link private file')
 source=source_input.resolve()
 if not source.is_file(): raise SystemExit('FAIL — migration source file missing')
 try:
  if int(getattr(source.stat(follow_symlinks=False),'st_nlink',1) or 1)!=1: raise SystemExit('FAIL — migration source must not be hardlinked; use one private regular file with a single filesystem link')
 except OSError: raise SystemExit('FAIL — migration source file identity cannot be inspected')
 try: source.relative_to(root)
 except ValueError: pass
 else: raise SystemExit('FAIL — private migration source must stay outside the final evidence root')
 py=json.loads(py_path.read_text(encoding='utf-8-sig')); rs=json.loads(rs_path.read_text(encoding='utf-8-sig'))
 digest=sha(source); ps=py.get('source') or {}; rr=rs.get('source') or {}
 if py.get('ok') is not True or rs.get('ok') is not True or rs.get('compiledRustRuntime') is not True: raise SystemExit('FAIL — migration stages are not both approved')
 if (py.get('privacy') or {}).get('rawFinancialValuesIncluded') is not False: raise SystemExit('FAIL — Python migration report is not marked privacy-safe')
 if ps.get('fileSha256')!=digest or rr.get('fileSha256')!=digest: raise SystemExit('FAIL — migration reports do not match the actual source file')
 if ps.get('authorityCanonicalSha256')!=rr.get('authorityCanonicalSha256'): raise SystemExit('FAIL — migration authority hash differs between Python and Rust')
 if run_id(rs.get('candidateRunId'))!=rid or rs.get('candidateExeSha256')!=exe: raise SystemExit('FAIL — compiled Rust migration report is not bound to this signed candidate execution')
 report={'evidenceVersion':4,'candidateRunId':rid,'signedCandidateEvidenceSha256':sha(signed),'candidateExeSha256':exe,'sourcePath':str(source),'sourceSize':source.stat().st_size,'sourceSha256':digest,'authorityCanonicalSha256':ps.get('authorityCanonicalSha256'),'pythonReportPath':str(py_path),'pythonReportSha256':sha(py_path),'rustReportPath':str(rs_path),'rustReportSha256':sha(rs_path),'privacyRule':'Source is real anonymized private evidence; do not copy it into public checkpoint artifacts.'}
 write_new_json(out,report); print('OK — real migration bound create-once to exact final-root reports + signed candidateRunId'); return 0
if __name__=='__main__': raise SystemExit(main())
