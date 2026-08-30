#!/usr/bin/env python3
from __future__ import annotations
import hashlib,importlib.util,json,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/final_release_status.py'
s=TOOL.read_text(encoding='utf-8')
for token in ['signed candidate is not bound to the exact root candidate-build.json','updater evidence is not bound to the exact signed-candidate.json']:
    if token not in s: raise SystemExit('FAIL — V61 same-candidate binding token missing: '+token)
spec=importlib.util.spec_from_file_location('frs',TOOL); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='borion-v61-') as td:
    ev=Path(td); art=ev/'app.exe'; inst=ev/'setup.exe'; art.write_bytes(b'app'); inst.write_bytes(b'installer')
    def h(p): return hashlib.sha256(p.read_bytes()).hexdigest()
    rootcand=ev/'candidate-build.json'; source=ev/'source-candidate-build.json'
    rootcand.write_text(json.dumps({'cargoLockSha256':'a'*64,'exe':{'unsignedContentSha256':'1'*64},'installer':{'unsignedContentSha256':'2'*64}}),encoding='utf-8')
    source.write_text(json.dumps({'cargoLockSha256':'b'*64,'compiledCommandSmokeEvidenceSha256':'3'*64,'aclPromotionEvidenceSha256':'4'*64,'exe':{'unsignedContentSha256':'1'*64},'installer':{'unsignedContentSha256':'2'*64}}),encoding='utf-8')
    signed={'status':'signed-candidate-not-release','candidateIdentityMatched':True,'sourceCandidateBuildEvidencePath':str(source),'sourceCandidateBuildEvidenceSha256':h(source),'cargoLockSha256':'b'*64,'compiledCommandSmokeEvidenceSha256':'3'*64,'aclPromotionEvidenceSha256':'4'*64,'exe':{'path':str(art),'size':art.stat().st_size,'sha256':h(art),'unsignedContentSha256':'1'*64,'signatureStatus':'Valid'},'installer':{'path':str(inst),'size':inst.stat().st_size,'sha256':h(inst),'unsignedContentSha256':'2'*64,'signatureStatus':'Valid'}}
    (ev/'signed-candidate.json').write_text(json.dumps(signed),encoding='utf-8')
    errors=m.block_windows(ev)['errors']
    if not any('exact root candidate-build.json' in x for x in errors): raise SystemExit('FAIL — V61 mixed root/signed candidate evidence was not rejected')
print('OK — V61 final gate rejects mixed candidate-build/signed-candidate evidence and binds updater proof to the exact signed report.')
