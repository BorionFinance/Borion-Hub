#!/usr/bin/env python3
from __future__ import annotations
import importlib.util
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
final_path=ROOT/'tools/final_release_status.py'; final=final_path.read_text(encoding='utf-8')
for token in [
    '$preflightData=Get-Content -Raw -LiteralPath $preflightEvidence | ConvertFrom-Json',
    'rustc version changed between frozen preflight and candidate build.',
    'cargo version changed between frozen preflight and candidate build.',
    'cargo-tauri version changed between frozen preflight and candidate build.',
    'cargo-audit version changed between frozen preflight and candidate build.',
    'toolchainVersions=$toolchainVersions',
]:
    if token not in build: raise SystemExit('FAIL — V88 same-run toolchain continuity missing from build: '+token)
if 'toolchainVersions=$candidate.toolchainVersions' not in seal:
    raise SystemExit('FAIL — V88 signed sealer does not preserve toolchain continuity record')
for token in ['candidate toolchain versions differ from frozen same-run preflight','version output differs from toolchain continuity record','signed candidate toolchain-version binding differs from source candidate']:
    if token not in final: raise SystemExit('FAIL — V88 final gate continuity token missing: '+token)
spec=importlib.util.spec_from_file_location('fr',final_path); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
for raw,want in [('rustc 1.98.0 (abc)','1.98.0'),('cargo 1.98.0','1.98.0'),('tauri-cli 2.11.4','2.11.4'),('cargo-audit 0.21.2','0.21.2')]:
    if m.semver_from_text(raw)!=want: raise SystemExit('FAIL — V88 semantic-version parser continuity check failed')
if m.semver_from_text('not-a-version') is not None: raise SystemExit('FAIL — V88 malformed tool version was accepted')
print('OK — V88 toolchain continuity: rustc/cargo/cargo-tauri/cargo-audit versions are captured after preflight, must match the same-run ready preflight, survive signing, and are revalidated by the final gate.')
