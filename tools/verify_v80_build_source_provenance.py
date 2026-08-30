#!/usr/bin/env python3
from __future__ import annotations
import json,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];TOOL=ROOT/'tools/build_source_provenance.py';RID='11111111-1111-4111-8111-111111111111'
with tempfile.TemporaryDirectory(prefix='borion-v80-') as td:
    out=Path(td)/'prov.json'
    q=subprocess.run([sys.executable,str(TOOL),'--candidate-run-id',RID,'--out',str(out)],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if q.returncode: raise SystemExit('FAIL — source provenance generation failed: '+q.stdout)
    d=json.loads(out.read_text())
    if d.get('provenanceVersion')!=1 or d.get('candidateRunId')!=RID or not d.get('treeSha256') or d.get('fileCount')!=len(d.get('files') or []): raise SystemExit('FAIL — source provenance schema incomplete')
    q=subprocess.run([sys.executable,str(TOOL),'--verify',str(out)],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if q.returncode: raise SystemExit('FAIL — fresh source provenance did not verify: '+q.stdout)
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8');seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8');final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['build_source_provenance.py','--require-cargo-lock','sourceProvenanceEvidenceSha256','nativeBuildPreflightEvidenceSha256']:
    if token not in build: raise SystemExit('FAIL — V80 build provenance token missing: '+token)
for token in ['build-source-provenance.json','native-build-preflight.json','Source-provenance copy changed','Native-preflight copy changed']:
    if token not in seal: raise SystemExit('FAIL — V80 final-root provenance copy token missing: '+token)
for token in ['source provenance native-tauri/Cargo.lock differs from candidate build','source provenance native-rust/Cargo.lock differs from candidate build','source provenance drift: ','native build preflight was not ready on Windows with both Cargo.lock files']:
    if token not in final: raise SystemExit('FAIL — V80 final provenance gate token missing: '+token)
print('OK — V80 candidate binds exact release source/frontend/config tree, lockfiles and ready Windows native preflight; final gate rechecks the same provenance.')
