#!/usr/bin/env python3
from __future__ import annotations
import subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/windows_acceptance_evidence.py'
s=TOOL.read_text(encoding='utf-8')
if "p.add_argument('--force'" in s: raise SystemExit('FAIL — V57 still exposes destructive --force ledger reset')
if "open('x'" not in s or 'initialize a new ledger path instead of resetting evidence' not in s:
    raise SystemExit('FAIL — V57 create-once ledger guard missing')
with tempfile.TemporaryDirectory(prefix='borion-v57-') as td:
    ledger=Path(td)/'windows-acceptance-results.json'
    subprocess.run([sys.executable,str(TOOL),'init','--out',str(ledger)],check=True,stdout=subprocess.PIPE,text=True)
    before=ledger.read_bytes()
    q=subprocess.run([sys.executable,str(TOOL),'init','--out',str(ledger)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if q.returncode==0: raise SystemExit('FAIL — V57 allowed ledger reset on the same path')
    if ledger.read_bytes()!=before: raise SystemExit('FAIL — V57 failed init mutated the existing ledger')
print('OK — V57 Windows ledger is create-once; reset/overwrite requires a new ledger path.')
