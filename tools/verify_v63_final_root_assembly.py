#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ps=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
for token in [
 "Join-Path $EvidenceDir 'candidate-build.json'",
 "Join-Path $EvidenceDir 'compiled-command-smoke.json'",
 "Join-Path $EvidenceDir 'acl-promotion.json'",
 'finalRootAssembled=$true',
 'Candidate compiled-smoke evidence changed before signed sealing.',
 'Candidate ACL-promotion evidence changed before signed sealing.',
]:
 if token not in ps: raise SystemExit('FAIL — V63 final-root assembly token missing: '+token)
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['signed candidate was not assembled as a self-contained final evidence root','signed candidate source path is not final-root candidate-build.json']:
 if token not in final: raise SystemExit('FAIL — V63 final gate does not enforce assembled root: '+token)
print('OK — V63 signed sealer assembles candidate-build + compiled smoke + ACL provenance into one self-contained final evidence root and final gate requires it.')
