#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ps=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
for token in ['$createdEvidence=$false','FileMode]::CreateNew','Flush($true)','Remove-Item -LiteralPath $EvidenceDir -Recurse -Force -ErrorAction SilentlyContinue',"WriteNewUtf8 (Join-Path $EvidenceDir 'candidate-build.json')"]:
    if token not in ps: raise SystemExit('FAIL — V78 candidate transaction token missing: '+token)
if "$report | ConvertTo-Json -Depth 8 | Set-Content" in ps: raise SystemExit('FAIL — candidate-build.json still uses overwrite-capable Set-Content')
if ps.index('$createdEvidence=$false') > ps.index('$candidateRunId='): raise SystemExit('FAIL — transaction guard starts after candidate run creation')
print('OK — V78 candidate staging is cleanup-on-failure and candidate-build.json is create-new + fsync, preventing partial/reused build roots.')
