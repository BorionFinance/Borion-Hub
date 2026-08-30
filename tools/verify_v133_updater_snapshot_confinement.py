#!/usr/bin/env python3
"""V133: updater before/after database snapshots must live in the final evidence root."""
from __future__ import annotations
import json,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/record_updater_rollback_evidence.py'; RID='11111111-1111-4111-8111-111111111111'
def args(root,signed,logs,b,a,out):
 return [sys.executable,str(TOOL),'--signed-candidate',str(signed),'--signed-update-success',str(logs[0]),'--interrupted-download',str(logs[1]),'--interrupted-install',str(logs[2]),'--database-before',str(b),'--database-after',str(a),'--out',str(out)]
with tempfile.TemporaryDirectory(prefix='borion-v133-') as td:
 base=Path(td); ev=base/'final'; ev.mkdir(); signed=ev/'signed-candidate.json'; signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'exe':{'sha256':'a'*64},'installer':{'sha256':'b'*64}}))
 logs=[ev/'UPD-SIGNED-ok.txt',ev/'UPD-DOWNLOAD-ok.txt',ev/'UPD-INSTALL-ok.txt']; [p.write_text('proof') for p in logs]
 outside1=base/'before.db'; outside2=base/'after.db'; outside1.write_bytes(b'db'); outside2.write_bytes(b'db')
 out=ev/'updater-rollback-evidence.json'; q=subprocess.run(args(ev,signed,logs,outside1,outside2,out),capture_output=True,text=True)
 if q.returncode==0 or 'must live inside the same final evidence root' not in (q.stdout+q.stderr): raise SystemExit('FAIL — V133 accepted updater database snapshots outside final root')
 inside1=ev/'UPD-DB-before.db'; inside2=ev/'UPD-DB-after.db'; inside1.write_bytes(b'db'); inside2.write_bytes(b'db')
 q=subprocess.run(args(ev,signed,logs,inside1,inside2,out),capture_output=True,text=True)
 if q.returncode!=0: raise SystemExit('FAIL — V133 rejected confined updater snapshots: '+q.stdout+q.stderr)
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
if "confined_file(item.get('path'),ev)" not in final or 'updater {label} snapshot' not in final: raise SystemExit('FAIL — V133 final gate does not re-confine updater snapshots')
print('OK — V133 updater snapshot confinement: both before/after database snapshots are create-time and final-gate confined to the closure-sealed evidence root.')
