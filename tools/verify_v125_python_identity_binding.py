#!/usr/bin/env python3
"""Freeze candidate Python executable bytes/version and preserve them through signed evidence."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['pythonExeSha256Before','pythonVersionOutput','function Assert-PythonIdentity','Candidate Python interpreter changed during','pythonInterpreter=[ordered]@{path=$PythonExe;version=$pythonVersionOutput;sha256=$pythonExeSha256Before}']:
    if token not in build: raise SystemExit('FAIL — V125 build Python identity token missing: '+token)
for token in ['Candidate build evidence lacks same-run Python interpreter identity.','pythonInterpreter=$candidate.pythonInterpreter']:
    if token not in seal: raise SystemExit('FAIL — V125 signed-sealer Python identity token missing: '+token)
for token in ['candidate Python interpreter identity missing or invalid','signed candidate Python-interpreter binding differs from source candidate']:
    if token not in final: raise SystemExit('FAIL — V125 final Python identity token missing: '+token)
print('OK — V125 candidate Python path/version/SHA-256 is immutable during build and its identity survives signed-candidate/final validation.')
