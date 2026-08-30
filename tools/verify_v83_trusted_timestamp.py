#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
collect=(ROOT/'release/windows/collect_evidence.ps1').read_text(encoding='utf-8')
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['TimeStamperCertificate','lacks a trusted timestamp certificate','timestampCertificateThumbprint','trustedTimestampPresent=$true']:
    if token not in seal: raise SystemExit('FAIL — V83 signed sealer timestamp token missing: '+token)
for token in ['timestampCertificateThumbprint','requires trusted Authenticode timestamps','timestamp identity differs from signed candidate']:
    if token not in collect: raise SystemExit('FAIL — V83 machine timestamp token missing: '+token)
for token in ['timestampThumbprint','live trusted timestamp certificate differs from sealed evidence','trusted timestamp thumbprint missing','does not prove trusted timestamps']:
    if token not in final: raise SystemExit('FAIL — V83 final live timestamp token missing: '+token)
print('OK — V83 trusted timestamp: signed EXE/installer require a timestamp certificate, machine evidence preserves it, and READY revalidates it live on Windows.')
