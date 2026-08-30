#!/usr/bin/env python3
"""Require one resolved Python executable from launcher through every candidate helper."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; CHECKPOINT=ROOT.parent
launcher=(CHECKPOINT/'GERAR_CANDIDATO_WINDOWS.cmd').read_text(encoding='utf-8')
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
required=[
    'set "BORION_PYTHON="',
    'py -3 -c "import sys; print(sys.executable)"',
    '"%BORION_PYTHON%" VERIFY_CHECKPOINT.py --hash-only --allow-generated-locks',
    '-PythonExe "%BORION_PYTHON%"',
    '[Parameter(Mandatory=$true)][string]$PythonExe',
    '& $PythonExe (Join-Path $Root',
]
missing=[x for x in required if x not in launcher+build]
if missing: raise SystemExit('FAIL — V124 selected-Python invariant missing: '+repr(missing))
if '& python ' in build: raise SystemExit('FAIL — V124 candidate build still resolves bare python from PATH')
print('OK — V124 candidate launcher resolves one Python executable and the PowerShell build uses that exact interpreter for every Python helper.')
