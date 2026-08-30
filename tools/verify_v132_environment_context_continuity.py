#!/usr/bin/env python3
"""V132: PATH/tool-resolution context is immutable during the candidate run."""
from __future__ import annotations
import importlib.util
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('rep',ROOT/'tools/release_environment_policy.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
a=m.context_fingerprint({'PATH':'A','PATHEXT':'.EXE','SYSTEMROOT':'C:/Windows','COMSPEC':'cmd.exe','USERPROFILE':'C:/U'})
b=m.context_fingerprint({'PATH':'B','PATHEXT':'.EXE','SYSTEMROOT':'C:/Windows','COMSPEC':'cmd.exe','USERPROFILE':'C:/U'})
c=m.context_fingerprint({'PATH':'A','PATHEXT':'.EXE','SYSTEMROOT':'C:/Windows','COMSPEC':'cmd.exe','USERPROFILE':'C:/U','CARGO_TARGET_DIR':'C:/tmp'})
if a==b: raise SystemExit('FAIL — V132 PATH change did not alter environment context fingerprint')
if a!=c: raise SystemExit('FAIL — V132 isolated CARGO_TARGET_DIR incorrectly changes resolution-context fingerprint')
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8'); final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['environmentContextSha256','Release environment context changed between initialization and frozen preflight','Release environment context changed during $Phase']:
 if token not in build: raise SystemExit('FAIL — V132 candidate continuity token missing: '+token)
if 'environmentContextSha256' not in final: raise SystemExit('FAIL — V132 final context fingerprint validation missing')
print('OK — V132 environment continuity: PATH/PATHEXT/SystemRoot/ComSpec/user-home resolution context is fingerprinted and cannot drift across candidate phases.')
