#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
b=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
s=(ROOT/'release/windows/run_compiled_command_smoke.ps1').read_text(encoding='utf-8')
for token in [
 "Candidate evidence directory already exists; refusing overwrite/reuse.",
 "yyyyMMdd-HHmmss-fff",
 "-AppendToCandidateEvidence",
]:
 if token not in b: raise SystemExit('FAIL — V53 build evidence no-clobber missing '+token)
for token in [
 "[switch]$AppendToCandidateEvidence",
 "Compiled-smoke evidence directory already exists; refusing overwrite/reuse.",
 "$ReservedOutputs=",
 "compiled-native-build-preflight.json",
 "Compiled-smoke evidence output already exists",
]:
 if token not in s: raise SystemExit('FAIL — V53 compiled-smoke no-clobber missing '+token)
if "New-Item -ItemType Directory -Force -Path $EvidenceDir" in b or "New-Item -ItemType Directory -Force -Path $EvidenceDir" in s:
 raise SystemExit('FAIL — V53 release evidence still uses Force on primary evidence directory')
print('OK — V53 candidate/compiled-smoke evidence directories and reserved outputs are create-once and refuse silent reuse.')
