#!/usr/bin/env python3
from __future__ import annotations
import importlib.util,json,tempfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ps=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
for token in ('Get-AuthenticodeSignature','signed-candidate.json','artifacts','signatureStatus'):
    if token not in ps: raise SystemExit('FAIL — signed-candidate sealer missing '+token)
wa=(ROOT/'tools/windows_acceptance_evidence.py').read_text(encoding='utf-8')
if "signed-candidate-not-release" not in wa: raise SystemExit('FAIL — Windows ledger can still bind unsigned candidate evidence')
spec=importlib.util.spec_from_file_location('frs',ROOT/'tools/final_release_status.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='borion-v23-') as td:
    ev=Path(td); art=ev/'artifacts'; art.mkdir(); exe=art/'app.exe'; ins=art/'setup.exe'; exe.write_bytes(b'exe'); ins.write_bytes(b'ins')
    def h(p): return hashlib.sha256(p.read_bytes()).hexdigest()
    signed={'status':'signed-candidate-not-release','exe':{'path':str(exe),'size':3,'sha256':h(exe),'signatureStatus':'Valid'},'installer':{'path':str(ins),'size':3,'sha256':h(ins),'signatureStatus':'Valid'}}
    (ev/'signed-candidate.json').write_text(json.dumps(signed))
    result=m.block_windows(ev)
    if any('signed exe SHA-256 changed' in x for x in result['errors']): raise SystemExit('FAIL — pristine signed artifact rejected')
    exe.write_bytes(b'tampered')
    result=m.block_windows(ev)
    if not any('signed exe SHA-256 changed' in x for x in result['errors']): raise SystemExit('FAIL — tampered signed artifact was not detected')
    outside=Path(td).parent/'borion-v23-outside.tmp'; outside.write_bytes(b'x')
    try:
        signed['exe']={'path':str(outside),'size':1,'sha256':h(outside),'signatureStatus':'Valid'}; (ev/'signed-candidate.json').write_text(json.dumps(signed))
        result=m.block_windows(ev)
        if not any('signed exe path escapes evidence directory' in x for x in result['errors']): raise SystemExit('FAIL — evidence path escape accepted')
    finally: outside.unlink(missing_ok=True)
print('OK — V23 signed candidate: Authenticode-sealed artifacts are copied into evidence, acceptance binds only signed candidate evidence, and final gate rehashes/confines artifact paths.')
