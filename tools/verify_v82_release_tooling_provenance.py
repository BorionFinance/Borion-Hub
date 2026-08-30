#!/usr/bin/env python3
from __future__ import annotations
import importlib.util, subprocess, sys, tempfile, json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/build_source_provenance.py'; RID='22222222-2222-4222-8222-222222222222'
with tempfile.TemporaryDirectory(prefix='borion-v82-') as td:
    out=Path(td)/'p.json'
    q=subprocess.run([sys.executable,str(TOOL),'--candidate-run-id',RID,'--out',str(out)],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if q.returncode: raise SystemExit('FAIL — V82 provenance generation failed: '+q.stdout)
    d=json.loads(out.read_text()); paths={x['path'] for x in d.get('files') or []}
    required={'release/windows/build_candidate.ps1','release/windows/run_compiled_command_smoke.ps1','release/windows/seal_signed_candidate.ps1','release/windows/collect_evidence.ps1','tools/build_source_provenance.py','tools/native_build_preflight.py','tools/final_release_status.py','tools/seal_release_evidence_manifest.py','tools/windows_acceptance_evidence.py','tools/seal_rar_acceptance.py','tools/bind_real_migration_source.py','release/STACK_FREEZE_TEMPLATE.json'}
    missing=sorted(required-paths)
    if missing: raise SystemExit('FAIL — V82 release tooling absent from provenance: '+', '.join(missing))
    q=subprocess.run([sys.executable,str(TOOL),'--verify',str(out)],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if q.returncode: raise SystemExit('FAIL — V82 fresh provenance rejected: '+q.stdout)
    d['files'][0]['sha256']='0'*64
    spec=importlib.util.spec_from_file_location('bp',TOOL); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    if not m.verify(d,False): raise SystemExit('FAIL — V82 tampered provenance row was accepted')
print('OK — V82 release tooling provenance: build/seal/evidence/final-gate scripts and security freeze are inside the candidate source tree hash.')
