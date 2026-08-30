#!/usr/bin/env python3
from __future__ import annotations
import hashlib,importlib.util,json,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ps=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
for token in ['same Authenticode signing certificate','FileMode]::CreateNew','Remove-Item -LiteralPath $EvidenceDir -Recurse -Force','sameSignerCertificate=$true','signerCertificateThumbprint=$exeRecord.certificateThumbprint']:
 if token not in ps: raise SystemExit('FAIL — V64 signed-sealer transaction/signer token missing: '+token)
spec=importlib.util.spec_from_file_location('frs',ROOT/'tools/final_release_status.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='borion-v64-') as td:
 ev=Path(td); a=ev/'artifacts'; a.mkdir(); exe=a/'app.exe'; ins=a/'setup.exe'; exe.write_bytes(b'exe'); ins.write_bytes(b'ins')
 h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 cand=ev/'candidate-build.json'; cand.write_text(json.dumps({'cargoLockSha256':'a'*64,'compiledCommandSmokeEvidenceSha256':'b'*64,'aclPromotionEvidenceSha256':'c'*64,'exe':{'unsignedContentSha256':'1'*64},'installer':{'unsignedContentSha256':'2'*64}}))
 signed={'evidenceVersion':2,'status':'signed-candidate-not-release','finalRootAssembled':True,'candidateIdentityMatched':True,'sameSignerCertificate':True,'signerCertificateThumbprint':'AAA','sourceCandidateBuildEvidencePath':str(cand),'sourceCandidateBuildEvidenceSha256':h(cand),'cargoLockSha256':'a'*64,'compiledCommandSmokeEvidenceSha256':'b'*64,'aclPromotionEvidenceSha256':'c'*64,'exe':{'path':str(exe),'size':3,'sha256':h(exe),'unsignedContentSha256':'1'*64,'signatureStatus':'Valid','certificateThumbprint':'AAA'},'installer':{'path':str(ins),'size':3,'sha256':h(ins),'unsignedContentSha256':'2'*64,'signatureStatus':'Valid','certificateThumbprint':'BBB'}}
 (ev/'signed-candidate.json').write_text(json.dumps(signed))
 errors=m.block_windows(ev)['errors']
 if not any('signer certificate identity differs' in x for x in errors): raise SystemExit('FAIL — V64 final gate accepted mismatched signer certificates')
print('OK — V64 signed sealer is create-new/cleanup-on-failure and requires one certificate identity for signed EXE + installer.')
