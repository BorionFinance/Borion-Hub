#!/usr/bin/env python3
"""V135: signed-candidate PE identity must reuse the exact candidate-bound Python interpreter."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
s=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
need=[
    "$CandidatePythonExe=[System.IO.Path]::GetFullPath([string]$candidate.pythonInterpreter.path)",
    "$CandidatePythonSha256=[string]$candidate.pythonInterpreter.sha256",
    "$CandidatePythonVersion=[string]$candidate.pythonInterpreter.version",
    "Assert-CandidatePythonIdentity 'signed-candidate initialization'",
    "& $CandidatePythonExe (Join-Path $Root 'tools\\pe_authenticode_content_hash.py')",
    "Candidate-bound Python interpreter SHA-256 changed",
    "Candidate-bound Python interpreter version changed",
    "Assert-CandidatePythonIdentity 'signed-candidate completion'",
]
for token in need:
    if token not in s: raise SystemExit('FAIL — V135 signed sealer Python binding token missing: '+token)
if '& python ' in s.lower(): raise SystemExit('FAIL — V135 signed sealer still resolves bare python from PATH')
print('OK — V135 signed PE verification reuses and revalidates the exact candidate Python path/version/SHA-256 through signed-root assembly.')
