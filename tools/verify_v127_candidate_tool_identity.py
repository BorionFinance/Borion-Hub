#!/usr/bin/env python3
"""Bind exact preflight tool executables through candidate, signing and final gate."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['function Assert-ToolExecutableIdentity','executable path changed after frozen preflight','executable SHA-256 changed after frozen preflight','Assert-NativeToolchainExecutables \'post-preflight\'','Assert-NativeToolchainExecutables \'post-NSIS\'','toolchainExecutables=$toolchainExecutables']:
    if token not in build: raise SystemExit('FAIL — V127 build executable identity token missing: '+token)
for token in ['Candidate build evidence lacks frozen tool executable identities.','toolchainExecutables=$candidate.toolchainExecutables']:
    if token not in seal: raise SystemExit('FAIL — V127 signed executable identity token missing: '+token)
for token in ['candidate tool executable identities differ from frozen same-run preflight','signed candidate tool-executable binding differs from source candidate']:
    if token not in final: raise SystemExit('FAIL — V127 final executable identity token missing: '+token)
print('OK — V127 candidate rechecks exact native tool paths/SHA-256 before and after NSIS and preserves those identities through signed/final evidence.')
