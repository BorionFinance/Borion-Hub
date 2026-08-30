#!/usr/bin/env python3
from __future__ import annotations
import importlib.util, json, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/final_release_status.py'
spec=importlib.util.spec_from_file_location('fr',TOOL); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
RID='33333333-3333-4333-8333-333333333333'
with tempfile.TemporaryDirectory(prefix='borion-v85-') as td:
    ev=Path(td); (ev/'sub').mkdir(); (ev/'a.txt').write_text('A'); (ev/'sub/b.bin').write_bytes(b'B')
    signed=ev/'signed-candidate.json'; signed.write_text(json.dumps({'candidateRunId':RID})+'\n')
    rows,errs=m.closure_records(ev)
    if errs: raise SystemExit('FAIL — V85 clean fixture scan failed: '+repr(errs))
    manifest={'manifestVersion':1,'candidateRunId':RID,'signedCandidateEvidenceSha256':m.sha(signed),'fileCount':len(rows),'treeSha256':m.closure_tree_hash(rows),'files':rows}
    mp=ev/'release-evidence-manifest.json'; mp.write_text(json.dumps(manifest)+'\n')
    if m.verify_closure_manifest(ev): raise SystemExit('FAIL — V85 fresh closure manifest rejected: '+repr(m.verify_closure_manifest(ev)))
    (ev/'a.txt').write_text('tampered')
    if not m.verify_closure_manifest(ev): raise SystemExit('FAIL — V85 changed file did not break closure manifest')
    (ev/'a.txt').write_text('A'); (ev/'extra.txt').write_text('extra')
    if not m.verify_closure_manifest(ev): raise SystemExit('FAIL — V85 added file did not break closure manifest')
seal=(ROOT/'tools/seal_release_evidence_manifest.py').read_text(encoding='utf-8'); final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['primary_blocks(ev)','release-evidence-manifest.json already exists','Exact create-once closure']:
    if token not in seal: raise SystemExit('FAIL — V85 sealer token missing: '+token)
for token in ["'statusVersion':2",'closureReady','closureErrors','final release status output must not mutate the sealed evidence root']:
    if token not in final: raise SystemExit('FAIL — V85 final status closure token missing: '+token)
print('OK — V85 final evidence manifest: exact root file set/hash/size is sealed create-once; mutation or extra files invalidate release READY.')
