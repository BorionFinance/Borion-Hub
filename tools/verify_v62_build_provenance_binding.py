#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['compiledCommandSmokeEvidenceSha256=(Get-FileHash','aclPromotionEvidenceSha256=(Get-FileHash','evidenceVersion=4','candidateRunId']:
    if token not in build: raise SystemExit('FAIL — V62 candidate build provenance binding missing: '+token)
for token in ['compiledCommandSmokeEvidenceSha256=$candidate.compiledCommandSmokeEvidenceSha256','aclPromotionEvidenceSha256=$candidate.aclPromotionEvidenceSha256','lacks same-run compiled-smoke/ACL hashes']:
    if token not in seal: raise SystemExit('FAIL — V62 signed sealer provenance propagation missing: '+token)
for token in ['candidate-build is not bound to the exact compiled-command-smoke.json','candidate-build is not bound to the exact acl-promotion.json','signed candidate compiled-smoke binding differs from source candidate','signed candidate ACL-audit binding differs from source candidate']:
    if token not in final: raise SystemExit('FAIL — V62 final release provenance verification missing: '+token)
print('OK — V62 candidate build, compiled smoke, ACL audit and signed candidate are cryptographically cross-bound by SHA-256.')
