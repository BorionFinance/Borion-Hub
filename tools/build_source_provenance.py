#!/usr/bin/env python3
from __future__ import annotations
import argparse,hashlib,json,os,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
EXACT=[
 'native-rust/Cargo.toml','native-tauri/Cargo.toml','native-tauri/build.rs','native-tauri/rust-toolchain.toml','native-tauri/tauri.conf.json','native-tauri/capabilities/main.json',
 'port-contract/core-v6-vectors.json','release/NATIVE_PORT_MATRIX.json','release/WINDOWS_ACCEPTANCE_MATRIX.json','release/TAURI_CLI_FREEZE_PROVENANCE.json','release/STACK_FREEZE_TEMPLATE.json',
 'tools/native_build_preflight.py','tools/build_source_provenance.py','tools/verify_release_source_baseline.py','tools/verify_port_contract.py','tools/verify_compiled_smoke_evidence.py','tools/promote_acl_from_evidence.py',
 'tools/pe_authenticode_content_hash.py','tools/final_release_status.py','tools/seal_release_evidence_manifest.py','tools/windows_acceptance_evidence.py','tools/record_updater_rollback_evidence.py','tools/seal_rar_acceptance.py','tools/bind_real_migration_source.py'
]
TREES=['native-rust/src','native-tauri/src','frontend','release/windows']

def sha(p:Path)->str:
 h=hashlib.sha256()
 with p.open('rb') as f:
  for c in iter(lambda:f.read(1024*1024),b''):h.update(c)
 return h.hexdigest()
def rid(v)->str:
 try:return str(uuid.UUID(str(v)))
 except Exception:raise SystemExit('FAIL — build source provenance requires valid candidateRunId')
def files(require_lock:bool)->list[Path]:
 out=[]
 for rel in EXACT:
  p=ROOT/rel
  if not p.is_file():raise SystemExit('FAIL — build provenance source missing: '+rel)
  out.append(p)
 for rel in ('native-tauri/Cargo.lock','native-rust/Cargo.lock'):
  lock=ROOT/rel
  if lock.is_file():out.append(lock)
  elif require_lock:raise SystemExit('FAIL — build provenance requires '+rel)
 for tree in TREES:
  base=ROOT/tree
  if not base.is_dir():raise SystemExit('FAIL — build provenance tree missing: '+tree)
  out.extend(p for p in base.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix not in {'.pyc','.pyo'})
 uniq={p.resolve():p for p in out}
 return [uniq[k] for k in sorted(uniq,key=lambda x:(x.relative_to(ROOT.resolve()).as_posix()))]
def records(require_lock:bool)->list[dict]:
 return [{'path':p.resolve().relative_to(ROOT.resolve()).as_posix(),'size':p.stat().st_size,'sha256':sha(p)} for p in files(require_lock)]
def tree_hash(rows:list[dict])->str:
 raw=json.dumps(rows,ensure_ascii=False,separators=(',',':'),sort_keys=True).encode();return hashlib.sha256(raw).hexdigest()
def verify(data:dict,require_lock:bool)->list[str]:
 errs=[]
 if data.get('provenanceVersion')!=1:errs.append('provenanceVersion invalid')
 rows=data.get('files') or []; expected=records(require_lock)
 if rows!=expected:errs.append('release source file set/hash/size differs from provenance manifest')
 if data.get('treeSha256')!=tree_hash(rows):errs.append('provenance treeSha256 invalid')
 if require_lock:
  for rel in ('native-tauri/Cargo.lock','native-rust/Cargo.lock'):
   if not any(x.get('path')==rel for x in rows):errs.append(rel+' absent from source provenance')
 return errs
def write_new(p:Path,data:dict):
 try:
  with p.open('x',encoding='utf-8',newline='\n') as f:f.write(json.dumps(data,ensure_ascii=False,indent=2)+'\n');f.flush();os.fsync(f.fileno())
 except FileExistsError:raise SystemExit('FAIL — build source provenance output already exists')
def main()->int:
 ap=argparse.ArgumentParser();ap.add_argument('--candidate-run-id');ap.add_argument('--out',type=Path);ap.add_argument('--verify',type=Path);ap.add_argument('--require-cargo-lock',action='store_true');a=ap.parse_args()
 if bool(a.out)==bool(a.verify):raise SystemExit('FAIL — choose exactly one of --out or --verify')
 if a.out:
  run=rid(a.candidate_run_id);rows=records(a.require_cargo_lock);data={'provenanceVersion':1,'candidateRunId':run,'fileCount':len(rows),'treeSha256':tree_hash(rows),'files':rows,'rule':'Exact release-affecting source/config/frontend plus Windows release tooling used by this candidate; target/build outputs are excluded.'};write_new(a.out,data);print(f'OK — build source provenance sealed: {len(rows)} files');return 0
 data=json.loads(a.verify.read_text(encoding='utf-8-sig'));errs=verify(data,a.require_cargo_lock)
 if errs:
  print('FAIL — build source provenance drift');[print(' -',x) for x in errs];return 1
 print(f"OK — build source provenance verified: {data.get('fileCount')} files");return 0
if __name__=='__main__':raise SystemExit(main())
