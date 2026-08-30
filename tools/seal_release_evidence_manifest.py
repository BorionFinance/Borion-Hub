#!/usr/bin/env python3
from __future__ import annotations
import argparse, importlib.util, json, os, uuid
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location('borion_final_status',ROOT/'tools/final_release_status.py')
FR=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(FR)


def canonical_run_id(v)->str:
    try:return str(uuid.UUID(str(v)))
    except Exception:raise SystemExit('FAIL — signed candidate candidateRunId invalid')


def write_new(path:Path,data:dict)->None:
    raw=json.dumps(data,ensure_ascii=False,indent=2)+'\n'
    try:
        with path.open('x',encoding='utf-8',newline='\n') as f:
            f.write(raw); f.flush(); os.fsync(f.fileno())
    except FileExistsError:
        raise SystemExit('FAIL — release-evidence-manifest.json already exists; final evidence is create-once')


def main()->int:
    ap=argparse.ArgumentParser(description='Seal exact final Borion release evidence root after all four primary blocks are ready.')
    ap.add_argument('--evidence-dir',type=Path,required=True)
    a=ap.parse_args(); ev=a.evidence_dir.resolve()
    if not ev.is_dir():raise SystemExit('FAIL — evidence directory missing')
    out=ev/'release-evidence-manifest.json'
    if os.path.lexists(out):raise SystemExit('FAIL — release evidence manifest path already exists (including links); never overwrite/reuse a sealed root')
    blocks=FR.primary_blocks(ev)
    not_ready=[b for b in blocks if not b.get('ready')]
    if not_ready:
        print('FAIL — cannot seal release evidence before all four primary blocks are ready')
        for b in not_ready:
            print(' -',b.get('id'),':','; '.join(b.get('errors') or ['not ready']))
        return 1
    signed=ev/'signed-candidate.json'
    if not signed.is_file():raise SystemExit('FAIL — signed-candidate.json missing')
    sd=FR.read(signed); rid=canonical_run_id(sd.get('candidateRunId'))
    rows,errors=FR.closure_records(ev)
    if errors:
        print('FAIL — final evidence root contains unsafe entries')
        for e in errors:print(' -',e)
        return 1
    manifest={
        'manifestVersion':1,
        'candidateRunId':rid,
        'signedCandidateEvidenceSha256':FR.sha(signed),
        'fileCount':len(rows),
        'treeSha256':FR.closure_tree_hash(rows),
        'files':rows,
        'rule':'Exact create-once closure of every regular file in the final evidence root except this manifest. Any later addition/removal/change invalidates READY.'
    }
    write_new(out,manifest)
    errs=FR.verify_closure_manifest(ev)
    if errs:
        try:out.unlink()
        except FileNotFoundError:pass
        print('FAIL — freshly written release evidence manifest did not verify')
        for e in errs:print(' -',e)
        return 1
    print(f'OK — final release evidence root sealed: {len(rows)} files, candidateRunId={rid}')
    return 0

if __name__=='__main__':raise SystemExit(main())
