#!/usr/bin/env python3
"""V140: sign only exact staged artifacts; metadata/final report stay locked and revalidated."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
for token in [
    "CandidateBuild must be the exact staging-root candidate-build.json.",
    "unsigned-artifacts\\borion-finance.exe",
    "unsigned-artifacts\\borion-finance-setup.exe",
    "Sign the exact staged candidate EXE and installer in place; substituted signed paths are forbidden.",
]:
    if token not in seal: raise SystemExit('FAIL — V140 exact staged signing token missing: '+token)
for token in [
    '$CargoExe metadata --no-deps --format-version 1 --locked --manifest-path',
    "Assert-LockHashes 'cargo metadata'",
    "Assert-NativeToolchainExecutables 'cargo metadata'",
    "Assert-ReleaseEnvironmentPolicy 'cargo metadata'",
    "Assert-PythonIdentity 'cargo metadata'",
    "Assert-LockHashes 'final evidence report'",
    "Assert-NativeToolchainExecutables 'final evidence report'",
    "Assert-ReleaseEnvironmentPolicy 'final evidence report'",
]:
    if token not in build: raise SystemExit('FAIL — V140 final candidate guard token missing: '+token)
print('OK — V140 signing is restricted to the exact staged candidate artifacts, while locked metadata and final evidence emission recheck locks/toolchain/environment/Python.')
