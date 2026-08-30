#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=ROOT/'release/windows/seal_signed_candidate.ps1'
s=p.read_text(encoding='utf-8')
need=[
  "$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path",
  "$Root = (Resolve-Path (Join-Path $ScriptDir '..\\..')).Path",
  "Join-Path $Root 'tools\\pe_authenticode_content_hash.py'",
]
for token in need:
    if token not in s: raise SystemExit('FAIL — V51 signed sealer root/provenance token missing: '+token)
# The helper path must not rely on Split-Path against an uninitialized ScriptDir inside PeIdentity.
if "Join-Path (Split-Path -Parent $ScriptDir)" in s:
    raise SystemExit('FAIL — V51 signed sealer still resolves PE helper from fragile nested ScriptDir expression')
root_pos=s.find("$Root =")
use_pos=s.find("Join-Path $Root 'tools\\pe_authenticode_content_hash.py'")
if root_pos<0 or use_pos<root_pos: raise SystemExit('FAIL — V51 root is not initialized before PE helper use')
print('OK — V51 signed-candidate sealer initializes ScriptDir/Root deterministically before resolving the PE identity helper.')
