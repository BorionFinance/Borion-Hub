#!/usr/bin/env python3
"""V136: candidate + compiled smoke execute through the exact bound Python/Cargo paths."""
import re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
b=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
s=(ROOT/'release/windows/run_compiled_command_smoke.ps1').read_text(encoding='utf-8')
for token in [
    "$CargoExe=[System.IO.Path]::GetFullPath([string]$preflightData.tools.cargo.path)",
    '& $CargoExe test --manifest-path',
    '& $CargoExe check --manifest-path',
    '& $CargoExe tauri build --bundles nsis --target x86_64-pc-windows-msvc',
    "Start-Process -FilePath $CargoExe -ArgumentList @('audit','--json')",
    '-PythonExe $PythonExe -PythonSha256 $pythonExeSha256Before -CargoExe $CargoExe -CargoSha256',
]:
    if token not in b: raise SystemExit('FAIL — V136 candidate exact-executable token missing: '+token)
for token in [
    '[Parameter(Mandatory=$true)][string]$PythonExe',
    '[Parameter(Mandatory=$true)][string]$PythonSha256',
    '[Parameter(Mandatory=$true)][string]$CargoExe',
    '[Parameter(Mandatory=$true)][string]$CargoSha256',
    "Assert-BoundExecutable 'Python' $PythonExe $PythonSha256",
    "Assert-BoundExecutable 'Cargo' $CargoExe $CargoSha256",
    'Start-Process -FilePath $CargoExe -ArgumentList $args',
    "& $PythonExe (Join-Path $Root 'tools\\verify_compiled_smoke_evidence.py')",
]:
    if token not in s: raise SystemExit('FAIL — V136 compiled-smoke exact-executable token missing: '+token)
if re.search(r'(?im)^\s*&\s+python\b',s): raise SystemExit('FAIL — V136 compiled smoke still invokes bare python')
if "-FilePath 'cargo'" in s or re.search(r'(?im)^\s*&\s+cargo\b',b): raise SystemExit('FAIL — V136 release build still executes bare cargo from PATH')
print('OK — V136 candidate/compiled-smoke execution is bound to exact preflight-approved Python/Cargo executables instead of ambient PATH names.')
