#!/usr/bin/env python3
from __future__ import annotations
import importlib.util
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('pre',ROOT/'tools/native_build_preflight.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
cur=m.build_report(ROOT)
if 'CARGO_AUDIT_MISSING' not in cur.get('blockers',[]): raise SystemExit('FAIL — V86 checkpoint without cargo-audit was not fail-closed')
if (cur.get('tools') or {}).get('cargo-audit',{}).get('available') is not False: raise SystemExit('FAIL — V86 cargo-audit tool state unexpected on checkpoint host')
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8'); seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8'); final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['$CargoExe audit --version',"@('audit','--json')",'cargo-audit.json','vulnerabilities.found','cargoAuditEvidenceSha256','cargoAuditVersion']:
    if token not in build: raise SystemExit('FAIL — V86 build cargo-audit token missing: '+token)
for token in ['cargo-audit.json','cargoAuditEvidenceSha256','cargoAuditVersion','Cargo-audit copy changed']:
    if token not in seal: raise SystemExit('FAIL — V86 signed sealer audit token missing: '+token)
for token in ['cargo-audit.json missing','zero vulnerable dependencies','candidate-build cargo-audit version missing','signed candidate cargo-audit binding differs from source candidate']:
    if token not in final: raise SystemExit('FAIL — V86 final audit token missing: '+token)
print('OK — V86 dependency audit: Windows preflight requires cargo-audit; candidate build must produce zero-vulnerability JSON and final signed/root gates bind that exact audit evidence.')
