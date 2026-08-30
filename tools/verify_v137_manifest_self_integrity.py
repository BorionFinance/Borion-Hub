#!/usr/bin/env python3
"""V137: release-evidence-manifest.json itself cannot be a link/reparse/hardlink alias."""
import importlib.util, json, os, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/final_release_status.py'
spec=importlib.util.spec_from_file_location('borion_final_v137',TOOL); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='borion-v137-') as td:
    base=Path(td); ev=base/'ev'; ev.mkdir(); external=base/'manifest.json'; external.write_text('{}',encoding='utf-8')
    link=ev/'release-evidence-manifest.json'; link.symlink_to(external)
    errs=m.verify_closure_manifest(ev)
    if not any('itself must be a regular non-link/non-reparse file' in e for e in errs): raise SystemExit('FAIL — V137 accepted a symlinked closure manifest')
    link.unlink(); os.link(external,link)
    errs=m.verify_closure_manifest(ev)
    if not any('itself must not be hardlinked' in e for e in errs): raise SystemExit('FAIL — V137 accepted a hardlinked closure manifest')
sealer=(ROOT/'tools/seal_release_evidence_manifest.py').read_text(encoding='utf-8')
if 'os.path.lexists(out)' not in sealer: raise SystemExit('FAIL — V137 closure sealer does not reject pre-existing link paths')
print('OK — V137 the closure manifest itself must be a unique regular non-link/non-reparse file; pre-existing link paths are fail-closed.')
