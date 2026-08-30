#!/usr/bin/env python3
from __future__ import annotations
import argparse, hashlib, json, os, tempfile, uuid
from datetime import datetime, timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
# V55 compatibility invariant: cannot rebind Windows acceptance after any test has been recorded.
MATRIX=ROOT/'release/WINDOWS_ACCEPTANCE_MATRIX.json'
DEFAULT=ROOT/'release/WINDOWS_ACCEPTANCE_RESULTS.json'


def sha(path:Path)->str:
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()


def canonical_run_id(value)->str:
    try: return str(uuid.UUID(str(value)))
    except Exception: raise SystemExit('FAIL — candidateRunId must be a valid GUID/UUID')


def ensure_open_root(root:Path)->None:
    if (root.resolve()/'release-evidence-manifest.json').exists():
        raise SystemExit('FAIL — final evidence root is already closure-sealed; Windows acceptance mutation is forbidden')


def matrix_tests()->list[dict]:
    data=json.loads(MATRIX.read_text(encoding='utf-8'))
    tests=data.get('tests') or []; ids=[x.get('id') for x in tests]
    if len(tests)!=20 or ids!=[f'WIN-{i:02d}' for i in range(1,21)] or len(set(ids))!=20:
        raise SystemExit('FAIL — Windows acceptance matrix must be exact WIN-01..WIN-20')
    return tests


def matrix_row(test_id:str)->dict:
    rows={str(x.get('id')):x for x in matrix_tests()}
    if test_id not in rows: raise SystemExit('FAIL — unknown Windows acceptance id')
    return rows[test_id]


def blank()->dict:
    return {
      'resultsVersion':3,'matrixSha256':sha(MATRIX),'candidateRunId':None,'candidateBuildSha256':None,'installerSha256':None,
      'machineEvidenceSha256':None,'candidateBuildEvidenceSha256':None,
      'candidateBuildEvidencePath':None,'machineEvidencePath':None,
      'createdAtUtc':datetime.now(timezone.utc).isoformat(),
      'tests':[{'id':t['id'],'status':'pending','evidence':[],'note':''} for t in matrix_tests()],
      'passedCount':0,'failedCount':0,'pendingCount':20,'releaseApproved':False,
      'rule':'A passed item must be tied to immutable same-run evidence files named for that WIN id and the actual candidate artifact hashes. This ledger alone never signs or approves a release.'
    }


def normalize_counts(d:dict)->None:
    rows=d['tests']; d['passedCount']=sum(x['status']=='passed' for x in rows); d['failedCount']=sum(x['status']=='failed' for x in rows); d['pendingCount']=sum(x['status']=='pending' for x in rows); d['releaseApproved']=False


def write_new_json(path:Path,data:dict)->None:
    path.parent.mkdir(parents=True,exist_ok=True); text=json.dumps(data,ensure_ascii=False,indent=2)+'\n'
    try:
        with path.open('x',encoding='utf-8',newline='\n') as f:
            f.write(text); f.flush(); os.fsync(f.fileno())
    except FileExistsError:
        raise SystemExit('FAIL — ledger already exists; initialize a new ledger path instead of resetting evidence')


def replace_json_atomic(path:Path,data:dict)->None:
    path.parent.mkdir(parents=True,exist_ok=True); text=json.dumps(data,ensure_ascii=False,indent=2)+'\n'
    fd,tmp=tempfile.mkstemp(prefix=path.name+'.tmp-',dir=path.parent); tmp_path=Path(tmp)
    try:
        with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as f:
            f.write(text); f.flush(); os.fsync(f.fileno())
        os.replace(tmp_path,path)
    finally:
        try: tmp_path.unlink()
        except FileNotFoundError: pass


def verify_ref(item:dict,label:str,test_id:str)->Path:
    p=Path(str(item.get('path') or '')).resolve()
    if not p.is_file(): raise SystemExit(f'FAIL — {label} file missing after it was recorded: {p}')
    if not p.name.upper().startswith(test_id): raise SystemExit(f'FAIL — {label} filename must begin with {test_id}: {p.name}')
    if item.get('sha256')!=sha(p) or int(item.get('size') or -1)!=p.stat().st_size:
        raise SystemExit(f'FAIL — {label} changed after it was recorded: {p}')
    return p


def validate_immutable_state(d:dict)->None:
    cpath=d.get('candidateBuildEvidencePath'); mpath=d.get('machineEvidencePath')
    if cpath:
        cp=Path(str(cpath))
        if not cp.is_file() or sha(cp)!=d.get('candidateBuildEvidenceSha256'):
            raise SystemExit('FAIL — bound signed-candidate evidence changed or disappeared; start a new ledger')
    if mpath:
        mp=Path(str(mpath))
        if not mp.is_file() or sha(mp)!=d.get('machineEvidenceSha256'):
            raise SystemExit('FAIL — bound machine evidence changed or disappeared; start a new ledger')
    used:dict[Path,str]={}
    for row in d.get('tests') or []:
        if row.get('status')=='passed':
            for idx,item in enumerate(row.get('evidence') or []):
                p=verify_ref(item,f"{row.get('id')} passed evidence #{idx+1}",str(row.get('id')))
                prior=used.get(p)
                if prior and prior!=row.get('id'): raise SystemExit(f'FAIL — passed evidence file is reused across {prior} and {row.get("id")}: {p}')
                used[p]=str(row.get('id'))
            rid=str(row.get('id')); receipt_path=Path(str((row.get('receipt') or {}).get('path') or '')).resolve()
            if receipt_path != Path(str((d.get('candidateBuildEvidencePath') or '.'))).resolve().parent/f'{rid}-receipt.json':
                raise SystemExit(f'FAIL — {rid} receipt path is not exact final-root receipt')
            if not receipt_path.is_file() or (row.get('receipt') or {}).get('sha256')!=sha(receipt_path):
                raise SystemExit(f'FAIL — {rid} receipt changed or disappeared')
            receipt=json.loads(receipt_path.read_text(encoding='utf-8-sig'))
            if receipt.get('receiptVersion')!=1 or receipt.get('testId')!=rid or receipt.get('candidateRunId')!=d.get('candidateRunId') or receipt.get('matrixSha256')!=d.get('matrixSha256') or receipt.get('candidateBuildSha256')!=d.get('candidateBuildSha256') or receipt.get('machineEvidenceSha256')!=d.get('machineEvidenceSha256'):
                raise SystemExit(f'FAIL — {rid} receipt binding differs from ledger/candidate')


def load(path:Path)->dict:
    d=json.loads(path.read_text(encoding='utf-8-sig'))
    if d.get('resultsVersion')!=3: raise SystemExit('FAIL — Windows acceptance ledger version is not V71 resultsVersion=3')
    if d.get('matrixSha256')!=sha(MATRIX): raise SystemExit('FAIL — result ledger is for a different Windows matrix')
    expected=[f'WIN-{i:02d}' for i in range(1,21)]; rows=d.get('tests') or []
    if [x.get('id') for x in rows]!=expected: raise SystemExit('FAIL — result ledger test ids/order drifted')
    validate_immutable_state(d); return d


def require_final_name(path:Path,name:str,label:str)->Path:
    p=path.resolve()
    if p.name!=name: raise SystemExit(f'FAIL — {label} must be named {name} for the final evidence gate: {p}')
    return p


def confined_evidence_file(path:Path,root:Path,label:str)->Path:
    p=path.resolve(); r=root.resolve()
    try: p.relative_to(r)
    except ValueError: raise SystemExit(f'FAIL — {label} must live inside the same final evidence root: {p}')
    if not p.is_file(): raise SystemExit(f'FAIL — {label} file missing: {p}')
    return p


def evidence_entry(path:Path,root:Path,test_id:str)->dict:
    p=confined_evidence_file(path,root,'Windows acceptance evidence')
    if not p.name.upper().startswith(test_id): raise SystemExit(f'FAIL — passed evidence filename must begin with {test_id}: {p.name}')
    return {'path':str(p),'size':p.stat().st_size,'sha256':sha(p)}


def main()->int:
    ap=argparse.ArgumentParser(); sub=ap.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('init'); p.add_argument('--out',default=str(DEFAULT))
    p=sub.add_parser('bind-candidate'); p.add_argument('--ledger',default=str(DEFAULT)); p.add_argument('--candidate-build',required=True); p.add_argument('--machine-evidence',required=True)
    p=sub.add_parser('record'); p.add_argument('--ledger',default=str(DEFAULT)); p.add_argument('--id',required=True); p.add_argument('--status',choices=['passed','failed','pending'],required=True); p.add_argument('--evidence',action='append',default=[]); p.add_argument('--note',default='')
    args=ap.parse_args()
    if args.cmd=='init':
        out=require_final_name(Path(args.out),'windows-acceptance-results.json','Windows acceptance ledger'); ensure_open_root(out.parent)
        write_new_json(out,blank()); print(out); return 0
    ledger=require_final_name(Path(args.ledger),'windows-acceptance-results.json','Windows acceptance ledger'); evidence_root=ledger.resolve().parent; ensure_open_root(evidence_root); d=load(ledger)
    if args.cmd=='bind-candidate':
        c=confined_evidence_file(Path(args.candidate_build),evidence_root,'signed candidate evidence'); m=confined_evidence_file(Path(args.machine_evidence),evidence_root,'machine evidence')
        if c != evidence_root/'signed-candidate.json': raise SystemExit('FAIL — candidate binding must use final-root signed-candidate.json')
        if m != evidence_root/'machine-build-evidence.json': raise SystemExit('FAIL — machine binding must use final-root machine-build-evidence.json')
        ce=json.loads(c.read_text(encoding='utf-8-sig')); me=json.loads(m.read_text(encoding='utf-8-sig'))
        exe_rec=ce.get('exe') or {}; installer_rec=ce.get('installer') or {}; exe=exe_rec.get('sha256'); installer=installer_rec.get('sha256')
        if not exe or not installer: raise SystemExit('FAIL — candidate evidence lacks executable/installer hashes')
        if ce.get('evidenceVersion')!=3 or ce.get('status')!='signed-candidate-not-release' or ce.get('finalRootAssembled') is not True: raise SystemExit('FAIL — Windows acceptance must bind V69+ self-contained signed-candidate evidence')
        run_id=canonical_run_id(ce.get('candidateRunId'))
        if ce.get('sameSignerCertificate') is not True or not ce.get('signerCertificateThumbprint'): raise SystemExit('FAIL — signed candidate does not prove one signer certificate')
        if ce.get('trustedTimestampPresent') is not True: raise SystemExit('FAIL — signed candidate does not prove trusted Authenticode timestamps')
        if exe_rec.get('signatureStatus')!='Valid' or installer_rec.get('signatureStatus')!='Valid': raise SystemExit('FAIL — signed candidate evidence does not record Valid Authenticode signatures')
        if not exe_rec.get('certificateThumbprint') or exe_rec.get('certificateThumbprint')!=installer_rec.get('certificateThumbprint') or exe_rec.get('certificateThumbprint')!=ce.get('signerCertificateThumbprint'): raise SystemExit('FAIL — signed candidate signer certificate identity is incoherent')
        if me.get('evidenceVersion')!=3: raise SystemExit('FAIL — machine evidence version invalid')
        if canonical_run_id(me.get('candidateRunId'))!=run_id: raise SystemExit('FAIL — machine evidence candidateRunId differs from signed candidate')
        if me.get('signedCandidateEvidenceSha256')!=sha(c): raise SystemExit('FAIL — machine evidence is not bound to the exact signed-candidate.json')
        for label,mrec,srec in [('app',me.get('app') or {},exe_rec),('installer',me.get('installer') or {},installer_rec)]:
            if mrec.get('signatureStatus')!='Valid' or mrec.get('certificateThumbprint')!=srec.get('certificateThumbprint'): raise SystemExit(f'FAIL — machine evidence {label} signer/signature differs from signed candidate')
            if not srec.get('timestampCertificateThumbprint') or mrec.get('timestampCertificateThumbprint')!=srec.get('timestampCertificateThumbprint'): raise SystemExit(f'FAIL — machine evidence {label} trusted timestamp differs from signed candidate')
        if ((me.get('app') or {}).get('sha256'))!=exe: raise SystemExit('FAIL — machine evidence app hash differs from candidate build')
        if ((me.get('installer') or {}).get('sha256'))!=installer: raise SystemExit('FAIL — machine evidence installer hash differs from candidate build')
        new_binding={'candidateRunId':run_id,'candidateBuildSha256':exe,'installerSha256':installer,'machineEvidenceSha256':sha(m),'candidateBuildEvidenceSha256':sha(c),'candidateBuildEvidencePath':str(c),'machineEvidencePath':str(m)}
        current_binding={k:d.get(k) for k in new_binding}; already_bound=any(current_binding.values()); non_pending=any((row.get('status') or 'pending')!='pending' for row in d.get('tests') or [])
        if already_bound and current_binding==new_binding:
            print('OK — Windows ledger already bound to the same candidate + machine evidence'); return 0
        if already_bound and current_binding!=new_binding:
            reason='after acceptance evidence was recorded' if non_pending else 'after it was already bound'
            raise SystemExit(f'FAIL — cannot rebind Windows acceptance {reason}; initialize a new ledger for a new candidate/machine.')
        d.update(new_binding); d['boundAtUtc']=datetime.now(timezone.utc).isoformat(); replace_json_atomic(ledger,d); print('OK — bound Windows ledger to candidate + machine evidence'); return 0
    test_id=args.id.upper(); rows={x['id']:x for x in d['tests']}
    if test_id not in rows: raise SystemExit('FAIL — unknown Windows acceptance id')
    if args.status=='passed' and not (d.get('candidateRunId') and d.get('candidateBuildSha256') and d.get('installerSha256') and d.get('machineEvidenceSha256')): raise SystemExit('FAIL — cannot mark passed before ledger is bound to candidate + machine evidence')
    raw_entries=[evidence_entry(Path(x),evidence_root,test_id) for x in args.evidence]
    if args.status=='passed' and not raw_entries: raise SystemExit('FAIL — passed Windows acceptance item requires at least one immutable evidence file')
    existing=rows[test_id]
    if existing.get('status')=='passed':
        if args.status=='passed':
            receipt_path=evidence_root/f'{test_id}-receipt.json'
            try: receipt=json.loads(receipt_path.read_text(encoding='utf-8-sig'))
            except Exception: receipt={}
            same_record=receipt.get('rawEvidence')==raw_entries and receipt.get('note','')==args.note and existing.get('note','')==args.note
            if same_record:
                print(f'OK — {test_id} already has the identical passed evidence record'); return 0
        raise SystemExit('FAIL — passed Windows acceptance evidence is immutable; initialize a new ledger to replace or reset an approved item.')
    entries=list(raw_entries); receipt_ref=None; receipt_path=None
    if args.status=='passed':
        used={Path(str(item.get('path') or '')).resolve() for row in d['tests'] if row.get('id')!=test_id and row.get('status')=='passed' for item in row.get('evidence') or []}
        for item in raw_entries:
            if Path(item['path']).resolve() in used: raise SystemExit('FAIL — the same evidence file cannot be reused for a different passed WIN test')
        receipt_path=evidence_root/f'{test_id}-receipt.json'
        receipt={'receiptVersion':1,'testId':test_id,'candidateRunId':d.get('candidateRunId'),'matrixSha256':d.get('matrixSha256'),'candidateBuildSha256':d.get('candidateBuildSha256'),'installerSha256':d.get('installerSha256'),'machineEvidenceSha256':d.get('machineEvidenceSha256'),'candidateBuildEvidenceSha256':d.get('candidateBuildEvidenceSha256'),'evidenceRequirement':matrix_row(test_id).get('evidenceRequired'),'rawEvidence':raw_entries,'note':args.note,'recordedAtUtc':datetime.now(timezone.utc).isoformat()}
        write_new_json(receipt_path,receipt); receipt_ref=evidence_entry(receipt_path,evidence_root,test_id); entries.append(receipt_ref)
    try:
        existing.update({'status':args.status,'evidence':entries,'receipt':receipt_ref,'note':args.note,'recordedAtUtc':datetime.now(timezone.utc).isoformat()})
        normalize_counts(d); replace_json_atomic(ledger,d)
    except BaseException:
        if receipt_path:
            try: receipt_path.unlink()
            except FileNotFoundError: pass
        raise
    print(f'OK — {test_id} -> {args.status}'); return 0
if __name__=='__main__': raise SystemExit(main())
