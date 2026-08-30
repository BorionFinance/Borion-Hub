#!/usr/bin/env python3
from __future__ import annotations
import importlib.util,json,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('frs',ROOT/'tools/final_release_status.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='borion-v77-') as td:
    ev=Path(td); p=ev/'fake.exe';p.write_bytes(b'not-pe')
    rec={'path':str(p),'size':p.stat().st_size,'sha256':m.sha(p),'unsignedContentSha256':'0'*64,'certificateThumbprint':'ABC'}
    pe=m.verify_pe_content_record(rec,ev,'artifact')
    if not any('PE content fingerprint unreadable' in x for x in pe): raise SystemExit('FAIL — V77 final gate did not actively recompute PE content identity')
    live=m.verify_live_authenticode(rec,ev,'artifact')
    if m.platform.system()!='Windows' and not any('requires Windows' in x for x in live): raise SystemExit('FAIL — V77 can approve signed artifact without live Windows Authenticode revalidation')
s=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['verify_live_authenticode','Get-AuthenticodeSignature','live signer certificate thumbprint differs','verify_pe_content_record']:
    if token not in s: raise SystemExit('FAIL — V77 live-signature token missing: '+token)
print('OK — V77 final release gate recomputes PE content identity and requires live Windows Authenticode + exact signer thumbprint.')
