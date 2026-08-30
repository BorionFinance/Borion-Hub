#!/usr/bin/env python3
"""V138: final evidence closure rejects hardlinked regular files."""
import importlib.util, os, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/final_release_status.py'
spec=importlib.util.spec_from_file_location('borion_final_v138',TOOL); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='borion-v138-') as td:
    ev=Path(td); a=ev/'a.bin'; b=ev/'b.bin'; a.write_bytes(b'borion'); os.link(a,b)
    rows,errs=m.closure_records(ev)
    if not any('hardlinked regular file forbidden' in e for e in errs): raise SystemExit('FAIL — V138 closure scanner accepted hardlinked evidence')
    if rows: raise SystemExit('FAIL — V138 hardlinked evidence was included as trusted closure content')
print('OK — V138 closure scanning rejects hardlinked regular files, preventing alias-based mutation outside the apparent evidence path set.')
