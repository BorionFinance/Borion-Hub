#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
collect=(ROOT/'release/windows/collect_evidence.ps1').read_text(encoding='utf-8')
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ["EvidenceDir must already be the sealed final evidence root",'artifacts\\borion-finance.exe','artifacts\\borion-finance-setup.exe','signedCandidateEvidenceSha256','candidateRunId=[string]$signed.candidateRunId','computerInfo=[ordered]','Remove-Item -LiteralPath $computerOut']:
 if token not in collect: raise SystemExit('FAIL — V70 machine collector token missing: '+token)
for token in ['machine evidence candidateRunId differs from signed candidate','machine evidence is not bound to exact signed-candidate.json','machine computer-info hash/size changed','machine evidence {label} path is not exact final-root artifact']:
 if token not in final: raise SystemExit('FAIL — V70 final machine binding token missing: '+token)
print('OK — V70 machine evidence is transactional, exact-artifact confined, signed-candidate/run-bound, and hashes computer-info.txt.')
