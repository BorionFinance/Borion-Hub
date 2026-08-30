#!/usr/bin/env python3
"""Bind release-affecting source/tooling to the approved checkpoint checksum baseline.

Cargo.lock files are intentionally excluded because a clean Windows bootstrap may create them
only after this pre-build checkpoint-source verification. They are independently sealed later.
"""
from __future__ import annotations
import argparse, hashlib, importlib.util, json, os, uuid
from pathlib import Path
PROJECT=Path(__file__).resolve().parents[1]
CHECKPOINT=PROJECT.parent
CHECKSUMS=CHECKPOINT/'PROJECT_FILE_SHA256SUMS.txt'
VERSION_FILE=CHECKPOINT/'CHECKPOINT_VERSION.txt'
_SRC_SPEC=importlib.util.spec_from_file_location('borion_source_provenance',PROJECT/'tools/build_source_provenance.py')
_SRC=importlib.util.module_from_spec(_SRC_SPEC); _SRC_SPEC.loader.exec_module(_SRC)
LOCKS={'native-tauri/Cargo.lock','native-rust/Cargo.lock'}


def sha(path:Path)->str:
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()


def canonical_run_id(value)->str:
    try:return str(uuid.UUID(str(value)))
    except Exception:raise SystemExit('FAIL — checkpoint source baseline requires valid candidateRunId')


def checksum_map(checksum_file:Path=CHECKSUMS)->dict[str,str]:
    out={}
    for raw in checksum_file.read_text(encoding='utf-8').splitlines():
        if not raw.strip(): continue
        digest,rel=raw.split('  ',1)
        if rel in out: raise ValueError('duplicate checkpoint checksum entry: '+rel)
        out[rel]=digest
    return out


def release_rel_from_checkpoint(rel:str)->str|None:
    prefix='desktop-prototype/'
    if not rel.startswith(prefix): return None
    p=rel[len(prefix):]
    if p in LOCKS: return None
    if p in set(_SRC.EXACT): return p
    for tree in _SRC.TREES:
        if p.startswith(tree.rstrip('/')+'/'): return p
    return None


def current_release_files()->dict[str,Path]:
    rows={}
    for p in _SRC.files(False):
        rel=p.resolve().relative_to(PROJECT.resolve()).as_posix()
        if rel in LOCKS: continue
        rows[rel]=p
    return rows


def build_report(candidate_run_id:str, checksum_file:Path=CHECKSUMS)->dict:
    rid=canonical_run_id(candidate_run_id); cmap=checksum_map(checksum_file); current=current_release_files()
    expected={r for raw in cmap for r in [release_rel_from_checkpoint(raw)] if r is not None}
    actual=set(current)
    errors=[]
    missing=sorted(expected-actual); extra=sorted(actual-expected)
    if missing: errors.append('release baseline missing file(s): '+', '.join(missing))
    if extra: errors.append('release baseline unexpected file(s): '+', '.join(extra))
    rows=[]
    for rel in sorted(expected & actual):
        cp='desktop-prototype/'+rel; expected_sha=cmap.get(cp); actual_sha=sha(current[rel])
        rows.append({'path':rel,'expectedSha256':expected_sha,'actualSha256':actual_sha,'size':current[rel].stat().st_size})
        if not expected_sha or actual_sha!=expected_sha: errors.append('checkpoint SHA-256 drift: '+rel)
    raw=json.dumps(rows,ensure_ascii=False,separators=(',',':'),sort_keys=True).encode('utf-8')
    return {
        'baselineVersion':1,'candidateRunId':rid,'ok':not errors,
        'checkpointVersion':VERSION_FILE.read_text(encoding='utf-8').strip() if VERSION_FILE.is_file() else None,
        'checkpointChecksumListPath':str(checksum_file.resolve()),'checkpointChecksumListSha256':sha(checksum_file),
        'fileCount':len(rows),'treeSha256':hashlib.sha256(raw).hexdigest(),'files':rows,'errors':errors,
        'rule':'Release-affecting source/config/frontend/release tooling must match the approved checkpoint whitelist before candidate build. Cargo.lock files are excluded here and bound separately after clean Windows bootstrap.'
    }


def verify_report(report:dict, checksum_file:Path=CHECKSUMS)->list[str]:
    errors=[]
    try: rid=canonical_run_id(report.get('candidateRunId'))
    except SystemExit: return ['candidateRunId invalid']
    fresh=build_report(rid,checksum_file)
    if report.get('baselineVersion')!=1: errors.append('baselineVersion invalid')
    if report.get('ok') is not True or report.get('errors') not in ([],None): errors.append('baseline report was not clean')
    for key in ('checkpointVersion','checkpointChecksumListSha256','fileCount','treeSha256','files'):
        if report.get(key)!=fresh.get(key): errors.append(key+' differs from current approved checkpoint baseline')
    return errors


def write_new(path:Path,data:dict)->None:
    try:
        with path.open('x',encoding='utf-8',newline='\n') as f:
            f.write(json.dumps(data,ensure_ascii=False,indent=2)+'\n'); f.flush(); os.fsync(f.fileno())
    except FileExistsError: raise SystemExit('FAIL — checkpoint source baseline evidence already exists')


def main()->int:
    ap=argparse.ArgumentParser(); ap.add_argument('--candidate-run-id',required=True); ap.add_argument('--out',type=Path,required=True); a=ap.parse_args()
    try: report=build_report(a.candidate_run_id)
    except (OSError,ValueError) as exc: print('FAIL — checkpoint source baseline unreadable:',exc); return 2
    if not report['ok']:
        print('FAIL — release source differs from approved checkpoint baseline')
        for e in report['errors']: print(' -',e)
        return 1
    write_new(a.out,report); print(f"OK — checkpoint source baseline matched: {report['fileCount']} release-affecting files")
    return 0
if __name__=='__main__': raise SystemExit(main())
