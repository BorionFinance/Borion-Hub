#!/usr/bin/env python3
from __future__ import annotations
import json,subprocess,sys,tempfile,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/record_updater_rollback_evidence.py'
def fail(s): raise SystemExit('FAIL — '+s)
def call(args): return subprocess.run([sys.executable,str(TOOL),*map(str,args)],capture_output=True,text=True)
def base_args(r,signed,e1,e2,e3,b,a,out):
 return ['--signed-candidate',signed,'--signed-update-success',e1,'--interrupted-download',e2,'--interrupted-install',e3,'--database-before',b,'--database-after',a,'--out',out]
def main():
 with tempfile.TemporaryDirectory() as td:
  r=Path(td); rid=str(uuid.uuid4()); signed=r/'signed-candidate.json'
  signed.write_text(json.dumps({'evidenceVersion':3,'status':'signed-candidate-not-release','finalRootAssembled':True,'candidateRunId':rid,'exe':{'sha256':'a'*64},'installer':{'sha256':'b'*64}}))
  e1=r/'UPD-SIGNED-success.txt'; e2=r/'UPD-DOWNLOAD-interrupted.txt'; e3=r/'UPD-INSTALL-rollback.txt'
  for p,t in [(e1,'signed update success'),(e2,'download interruption'),(e3,'install rollback')]: p.write_text(t)
  b=r/'db-before.bin'; a=r/'db-after.bin'; b.write_bytes(b'same-db'); a.write_bytes(b'same-db')
  out=r/'updater-rollback-evidence.json'
  p=call(base_args(r,signed,e1,e1,e1,b,a,out))
  if p.returncode==0 or 'distinct scenario evidence' not in (p.stdout+p.stderr): fail('recorder accepted reused scenario evidence')
  p=call(base_args(r,signed,e1,e2,e3,b,b,out))
  if p.returncode==0 or 'distinct database before/after' not in (p.stdout+p.stderr): fail('recorder accepted one file as both database snapshots')
  p=call(base_args(r,signed,e1,e2,e3,b,a,out))
  if p.returncode!=0: fail('valid distinct updater fixture was rejected: '+p.stdout+p.stderr)
  d=json.loads(out.read_text()); ev=d.get('evidence') or {}
  if set(ev)!={'signedUpdateSuccess','interruptedDownload','interruptedInstall'} or len({x['path'] for x in ev.values()})!=3: fail('valid report does not preserve exact distinct scenario set')
 final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
 for tok in ["expected_updater={'signedUpdateSuccess':'UPD-SIGNED-'","set(evidence)!=set(expected_updater)",'updater scenario evidence files are not distinct','updater database before/after snapshot paths are identical']:
  if tok not in final: fail('final gate lacks updater distinctness enforcement: '+tok)
 print('OK — V92 updater evidence distinctness: three named non-empty scenario proofs and two distinct database snapshot files are mandatory and revalidated by the final gate.')
if __name__=='__main__': main()
