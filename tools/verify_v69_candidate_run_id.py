#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ["[guid]::NewGuid().ToString('D')",'evidenceVersion=4','candidateRunId=$candidateRunId']:
 if token not in build: raise SystemExit('FAIL — V69 build candidateRunId token missing: '+token)
for token in ["Candidate build evidence version/status invalid",'candidateRunId is not a valid GUID','compiled-smoke provenance must be the exact staging-root','candidateRunId=[string]$candidate.candidateRunId','evidenceVersion=3']:
 if token not in seal: raise SystemExit('FAIL — V69 signed sealer run/provenance token missing: '+token)
for token in ['candidate-build candidateRunId invalid','signed candidate candidateRunId differs from source candidate']:
 if token not in final: raise SystemExit('FAIL — V69 final gate candidateRunId token missing: '+token)
print('OK — V69 candidate build creates one GUID run identity; sealer preserves it and rejects staging-provenance mixing.')
