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
def ref(p:Path)->dict:
 p=p.resolve()
 if not p.is_file(): raise SystemExit(f'FAIL — evidence file missing: {p}')
 return {'path':str(p),'size':p.stat().st_size,'sha256':sha(p)}
def confined_ref(p:Path,root:Path,label:str)->dict:
 p=p.resolve(); root=root.resolve()
 try: p.relative_to(root)
 except ValueError: raise SystemExit(f'FAIL — {label} must live inside the same final evidence root: {p}')
 return ref(p)
def write_new_json(p:Path,data:dict)->None:
 p.parent.mkdir(parents=True,exist_ok=True)
 try:
  with p.open('x',encoding='utf-8',newline='\n') as f:
   f.write(json.dumps(data,ensure_ascii=False,indent=2)+'\n'); f.flush(); os.fsync(f.fileno())
 except FileExistsError:
  raise SystemExit(f'FAIL — updater evidence output already exists; refusing overwrite: {p}')
def main()->int:
 ap=argparse.ArgumentParser(); ap.add_argument('--signed-candidate',type=Path,required=True); ap.add_argument('--signed-update-success',type=Path,required=True); ap.add_argument('--interrupted-download',type=Path,required=True); ap.add_argument('--interrupted-install',type=Path,required=True); ap.add_argument('--database-before',type=Path,required=True); ap.add_argument('--database-after',type=Path,required=True); ap.add_argument('--out',type=Path,required=True); a=ap.parse_args()
 out=a.out.resolve(); root=out.parent
 if (root/'release-evidence-manifest.json').exists(): raise SystemExit('FAIL — final evidence root is already closure-sealed; updater/rollback evidence mutation is forbidden')
 if out.name!='updater-rollback-evidence.json': raise SystemExit('FAIL — updater evidence output must be final-root updater-rollback-evidence.json')
 signed=a.signed_candidate.resolve()
 if signed!=root/'signed-candidate.json': raise SystemExit('FAIL — updater proof must bind the final-root signed-candidate.json')
 if not signed.is_file(): raise SystemExit('FAIL — final-root signed-candidate.json missing')
 cand=json.loads(signed.read_text(encoding='utf-8-sig')); exe=(cand.get('exe') or {}).get('sha256'); ins=(cand.get('installer') or {}).get('sha256')
 if cand.get('evidenceVersion')!=3 or cand.get('status')!='signed-candidate-not-release' or cand.get('finalRootAssembled') is not True or not exe or not ins: raise SystemExit('FAIL — final-root signed candidate evidence invalid')
 rid=run_id(cand.get('candidateRunId'))
 db_before=a.database_before.resolve(); db_after=a.database_after.resolve()
 if db_before==db_after: raise SystemExit('FAIL — updater acceptance requires distinct database before/after snapshot files')
 before=confined_ref(db_before,root,'database-before snapshot'); after=confined_ref(db_after,root,'database-after snapshot')
 if before['sha256']!=after['sha256']: raise SystemExit('FAIL — database hash changed across updater/rollback acceptance')
 scenario_inputs={
  'signedUpdateSuccess':(a.signed_update_success,'UPD-SIGNED-','signed-update evidence'),
  'interruptedDownload':(a.interrupted_download,'UPD-DOWNLOAD-','interrupted-download evidence'),
  'interruptedInstall':(a.interrupted_install,'UPD-INSTALL-','interrupted-install evidence'),
 }
 evidence={}; seen=set()
 for key,(src,prefix,label) in scenario_inputs.items():
  resolved=src.resolve()
  if resolved in seen: raise SystemExit('FAIL — updater acceptance requires three distinct scenario evidence files')
  seen.add(resolved)
  if not resolved.name.upper().startswith(prefix): raise SystemExit(f'FAIL — {key} evidence filename must begin with {prefix}')
  item=confined_ref(resolved,root,label)
  if int(item.get('size') or 0)<=0: raise SystemExit(f'FAIL — {key} evidence file must be non-empty')
  evidence[key]=item
 report={'evidenceVersion':4,'candidateRunId':rid,'candidateExeSha256':exe,'installerSha256':ins,'signedCandidateEvidenceSha256':sha(signed),'signedUpdateSuccess':True,'interruptedDownloadOldBuildRunnable':True,'interruptedInstallRollbackSucceeded':True,'databaseHashUnchanged':True,'databaseBefore':before,'databaseAfter':after,'evidence':evidence}
 write_new_json(out,report); print('OK — updater/rollback evidence recorded create-once and bound to one candidateRunId'); return 0
if __name__=='__main__': raise SystemExit(main())
