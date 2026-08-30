#!/usr/bin/env python3
from __future__ import annotations
import importlib.util, json, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
TOOL=ROOT/'tools/final_release_status.py'
spec=importlib.util.spec_from_file_location('frs',TOOL); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='borion-final-v21-empty-') as td:
    status=m.build_status(Path(td))
if status['ready'] or status['remainingBlockCount']!=4: raise SystemExit('FAIL — empty evidence did not preserve all 4 release blocks')
ids=[x['id'] for x in status['blocks']]
if ids!=['rust-tauri-compiled-parity','rar-compressed-windows','windows-release','real-data-migration']: raise SystemExit('FAIL — final primary block ids drifted')
req=json.loads((ROOT/'release/FINAL_RELEASE_REQUIREMENTS.json').read_text(encoding='utf-8'))
if len(req.get('primaryBlocks') or [])!=4 or 'Do not sum' not in req.get('overlapNote',''): raise SystemExit('FAIL — final requirements counters/overlap warning missing')
# Source invariants: sealed checkpoint cannot claim release evidence.
w=json.loads((ROOT/'release/WINDOWS_ACCEPTANCE_RESULTS.json').read_text(encoding='utf-8'))
if w.get('passedCount')!=0 or w.get('pendingCount')!=20: raise SystemExit('FAIL — sealed checkpoint fabricated Windows acceptance')
matrix=json.loads((ROOT/'release/NATIVE_PORT_MATRIX.json').read_text(encoding='utf-8'))
if matrix.get('compiledSmokePassedCommandCount')!=0 or matrix.get('contractV4ParityPassedCommandCount')!=0: raise SystemExit('FAIL — sealed checkpoint fabricated compiled parity')
print('OK — V21 final release gate: 4 primary blocks remain fail-closed; exact command/WIN/RAR/migration counters are machine-readable and no sealed evidence is fabricated.')
