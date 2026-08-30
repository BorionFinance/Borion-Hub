#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
s=(ROOT/'release/windows/collect_evidence.ps1').read_text(encoding='utf-8')
for token in ['FileMode]::CreateNew','Machine evidence output already exists; refusing overwrite','machine-build-evidence.json','computer-info.txt']:
    if token not in s: raise SystemExit('FAIL — V59 machine evidence no-clobber token missing: '+token)
for forbidden in ['New-Item -ItemType Directory -Force -Path $EvidenceDir','Set-Content -Encoding UTF8 (Join-Path $EvidenceDir \'machine-build-evidence.json\')','Out-File -Encoding utf8 (Join-Path $EvidenceDir \'computer-info.txt\')']:
    if forbidden in s: raise SystemExit('FAIL — V59 still has overwrite-capable machine evidence writer')
print('OK — V59 machine/build evidence appends safely to an evidence root but refuses to overwrite its reserved outputs.')
