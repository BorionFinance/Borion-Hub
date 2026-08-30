#!/usr/bin/env python3
from __future__ import annotations
import argparse,hashlib,json,os,shutil,uuid
from pathlib import Path

def sha(p:Path)->str:
 h=hashlib.sha256()
 with p.open('rb') as f:
  for c in iter(lambda:f.read(1024*1024),b''): h.update(c)
 return h.hexdigest()
def run_id(v)->str:
 try:return str(uuid.UUID(str(v)))
 except Exception:raise SystemExit('FAIL — signed candidate candidateRunId invalid')
def copy_new(src:Path,dest:Path)->None:
 try:
  with src.open('rb') as r, dest.open('xb') as w:
   shutil.copyfileobj(r,w,1024*1024); w.flush(); os.fsync(w.fileno())
 except FileExistsError:
  raise SystemExit(f'FAIL — sealed RAR artifact already exists; refusing overwrite: {dest}')
def write_new_json(p:Path,data:dict)->None:
 try:
  with p.open('x',encoding='utf-8',newline='\n') as f:
   f.write(json.dumps(data,ensure_ascii=False,indent=2)+'\n'); f.flush(); os.fsync(f.fileno())
 except FileExistsError:
  raise SystemExit(f'FAIL — sealed RAR evidence already exists; refusing overwrite: {p}')
def main()->int:
 ap=argparse.ArgumentParser(); ap.add_argument('--signed-candidate',type=Path,required=True); ap.add_argument('--raw-report',type=Path,required=True); ap.add_argument('--rar4',type=Path,required=True); ap.add_argument('--rar5',type=Path,required=True); ap.add_argument('--backend',type=Path,required=True); ap.add_argument('--backend-version',required=True); ap.add_argument('--license-id',required=True); ap.add_argument('--redistribution-approved',action='store_true'); ap.add_argument('--evidence-dir',type=Path,required=True); a=ap.parse_args()
 if not a.redistribution_approved: raise SystemExit('FAIL — backend redistribution must be explicitly approved before sealing RAR evidence')
 out=a.evidence_dir.resolve()
 if (out/'release-evidence-manifest.json').exists(): raise SystemExit('FAIL — final evidence root is already closure-sealed; RAR evidence mutation is forbidden')
 if not out.is_dir(): raise SystemExit('FAIL — RAR evidence-dir must already be the sealed final evidence root')
 signed=a.signed_candidate.resolve()
 if signed!=out/'signed-candidate.json' or not signed.is_file(): raise SystemExit('FAIL — RAR proof must bind exact final-root signed-candidate.json')
 cand=json.loads(signed.read_text(encoding='utf-8-sig')); exe=(cand.get('exe') or {}).get('sha256')
 if cand.get('evidenceVersion')!=3 or cand.get('status')!='signed-candidate-not-release' or cand.get('finalRootAssembled') is not True or not exe: raise SystemExit('FAIL — final-root signed candidate evidence invalid')
 rid=run_id(cand.get('candidateRunId'))
 raw_path=a.raw_report.resolve()
 if not raw_path.is_file(): raise SystemExit('FAIL — raw compressed RAR report is missing')
 raw=json.loads(raw_path.read_text(encoding='utf-8-sig')); rows={x.get('fixture'):x for x in raw.get('fixtures') or []}
 if raw.get('ok') is not True or raw.get('reportVersion')!=1 or not all(x in rows for x in ('RAR4','RAR5')): raise SystemExit('FAIL — raw compressed RAR report is incomplete or unsupported')
 report_out=out/'rar-compressed-evidence.json'; raw_out=out/'rar-compressed-raw-report.json'; license_out=out/'rar-backend-license.json'; d=out/'rar-artifacts'
 if report_out.exists() or raw_out.exists() or license_out.exists() or d.exists(): raise SystemExit('FAIL — RAR acceptance outputs already exist; use a fresh evidence namespace')
 d.mkdir(); copies={}
 try:
  copy_new(raw_path,raw_out)
  for label,src,name in [('RAR4',a.rar4,'fixture-rar4.rar'),('RAR5',a.rar5,'fixture-rar5.rar'),('BACKEND',a.backend,'backend.bin')]:
   src=src.resolve()
   if not src.is_file(): raise SystemExit(f'FAIL — {label} file missing: {src}')
   dest=d/name; copy_new(src,dest); copies[label]=dest
  for label in ('RAR4','RAR5'):
   if int(rows[label].get('compressedMemberCount') or 0)<=0: raise SystemExit(f'FAIL — {label} raw report is not genuinely compressed')
   if rows[label].get('fileSha256')!=sha(copies[label]): raise SystemExit(f'FAIL — {label} raw report SHA differs from sealed fixture')
  binding={'candidateRunId':rid,'signedCandidateEvidenceSha256':sha(signed),'candidateExeSha256':exe}
  sealed={'ok':True,'reportVersion':5,**binding,'rawReportPath':str(raw_out),'rawReportSha256':sha(raw_out),'fixtures':[dict(rows[label],path=str(copies[label]),size=copies[label].stat().st_size) for label in ('RAR4','RAR5')],'privacy':raw.get('privacy') or {}}
  lic={'evidenceVersion':3,**binding,'redistributionApproved':True,'licenseId':a.license_id,'backendVersion':a.backend_version,'backendBinaryPath':str(copies['BACKEND']),'backendBinarySize':copies['BACKEND'].stat().st_size,'backendBinarySha256':sha(copies['BACKEND'])}
  write_new_json(report_out,sealed); write_new_json(license_out,lic)
 except BaseException:
  if d.exists(): shutil.rmtree(d,ignore_errors=True)
  for p in (report_out,raw_out,license_out):
   try: p.unlink()
   except FileNotFoundError: pass
  raise
 print('OK — sealed RAR4/RAR5 + backend/license bound create-once to one signed candidateRunId'); return 0
if __name__=='__main__': raise SystemExit(main())
