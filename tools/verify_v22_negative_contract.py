#!/usr/bin/env python3
from __future__ import annotations
import json, importlib.util, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
v=json.loads((ROOT/'port-contract/core-v6-vectors.json').read_text(encoding='utf-8'))
neg=v.get('commandNegativeTranscript') or {}; rows=neg.get('cases') or []
names=[x.get('name') for x in rows]
if neg.get('caseCount')!=20 or len(rows)!=20 or len(set(names))!=20: raise SystemExit('FAIL — command negative transcript is not exact 20 unique cases')
if any(x.get('errorType')!='ValidationError' for x in rows): raise SystemExit('FAIL — negative transcript error type drift')
source=(ROOT/'tools/native_tauri_runtime.rs').read_text(encoding='utf-8')
for name in names:
    if f'(\"{name}\",' not in source: raise SystemExit(f'FAIL — Rust negative source missing {name}')
if 'BORION_NEGATIVE_CONTRACT_V4_PASS:{name}' not in source: raise SystemExit('FAIL — Rust negative pass marker missing')
# Transcript parser must reject missing/duplicate/extra negative evidence.
spec=importlib.util.spec_from_file_location('ev',ROOT/'tools/verify_compiled_smoke_evidence.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
cmds=m.expected_commands(); negatives=m.expected_negative_cases()
base='\n'.join([*(f'BORION_COMPILED_SMOKE_PASS:{x}' for x in cmds),*(f'BORION_CONTRACT_V4_PASS:{x}' for x in cmds),*(f'BORION_NEGATIVE_CONTRACT_V4_PASS:{x}' for x in negatives)])+'\n'
_,_,found,errs=m.validate(base)
if errs or len(found)!=20: raise SystemExit('FAIL — perfect negative transcript rejected')
for bad in [base.replace(f'BORION_NEGATIVE_CONTRACT_V4_PASS:{negatives[0]}\n','',1),base+f'BORION_NEGATIVE_CONTRACT_V4_PASS:{negatives[0]}\n',base+'BORION_NEGATIVE_CONTRACT_V4_PASS:unexpected-case\n']:
    if not m.validate(bad)[3]: raise SystemExit('FAIL — malformed negative transcript accepted')
print('OK — V22 negative contract: 20 structured Python-oracle invalid cases are frozen, Rust source exercises them, and durable compiled evidence requires exact 20/20 markers.')
