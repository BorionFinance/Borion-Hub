#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
s=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
need=[
 "if(Test-Path -LiteralPath $EvidenceDir){ throw 'Signed evidence directory already exists; refusing overwrite/reuse.' }",
 "New-Item -ItemType Directory -Path $EvidenceDir",
 'function CopyNew',
 '[System.IO.FileMode]::CreateNew',
 'CopyNew $SignedExe $exeCopy',
 'CopyNew $SignedInstaller $installerCopy',
 'CopyNew $CandidateBuild $candidateCopy',
]
for t in need:
    if t not in s: raise SystemExit('FAIL — V52 immutable evidence token missing: '+t)
for bad in [
 "Copy-Item -LiteralPath $SignedExe -Destination $exeCopy -Force",
 "Copy-Item -LiteralPath $SignedInstaller -Destination $installerCopy -Force",
 "Copy-Item -LiteralPath $CandidateBuild -Destination $candidateCopy -Force",
 "New-Item -ItemType Directory -Force -Path $EvidenceDir",
]:
    if bad in s: raise SystemExit('FAIL — V52 signed evidence still permits overwrite/reuse: '+bad)
print('OK — V52 signed release evidence is create-once: existing roots are refused and all sealed copies use CreateNew/no-clobber semantics.')
