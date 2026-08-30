#!/usr/bin/env python3
from __future__ import annotations
import hashlib, importlib.util, json, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
RID='11111111-1111-4111-8111-111111111111'
spec=importlib.util.spec_from_file_location('frs',ROOT/'tools/final_release_status.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='borion-v76-') as td:
    ev=Path(td); expected=m.expected_commands(); sh=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    smoke=ev/'compiled-command-smoke.json'; acl=ev/'acl-promotion.json'; cand=ev/'candidate-build.json'
    smoke_data={'evidenceVersion':4,'candidateRunId':RID,'status':'compiled-contract-v4-passed-not-full-oracle-equality','pythonOracleContractV4VerifiedInPipeline':True,'compiledSmokePassedCommandCount':46,'contractV4ParityPassedCommandCount':46,'negativeContractV4PassedCaseCount':20,'negativeContractV4RequiredCaseCount':20,'commands':[{'command':c,'compiledSmoke':'passed','contractV4Parity':'passed'} for c in expected],'provenance':{'cargoLockSha256':'a'*64,'contractVectorSha256':m.sha(ROOT/'port-contract/core-v6-vectors.json'),'nativeMatrixSha256':m.sha(ROOT/'release/NATIVE_PORT_MATRIX.json')}}
    smoke.write_text(json.dumps(smoke_data))
    perms=['allow-'+c.replace('_','-') for c in expected]
    acl_data={'promotionVersion':2,'candidateRunId':RID,'status':'acl-promoted-from-compiled-contract-v4-evidence','evidenceSha256':sh(smoke),'commandCount':46,'permissions':perms}
    acl.write_text(json.dumps(acl_data))
    cand_data={'evidenceVersion':4,'candidateRunId':RID,'status':'candidate-not-release','cargoLockSha256':'a'*64,'compiledCommandSmokeEvidenceSha256':sh(smoke),'aclPromotionEvidenceSha256':sh(acl)}
    cand.write_text(json.dumps(cand_data))
    r=m.block_native(ev)
    if any('ACL promotion' in x for x in r['errors']): raise SystemExit('FAIL — exact V76 ACL lineage rejected: '+repr(r['errors']))
    acl_data['commandCount']=45; acl.write_text(json.dumps(acl_data)); cand_data['aclPromotionEvidenceSha256']=sh(acl);cand.write_text(json.dumps(cand_data))
    r=m.block_native(ev)
    if r['ready'] or not any('semantic permission set' in x for x in r['errors']): raise SystemExit('FAIL — semantically incomplete ACL audit accepted')
seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
for token in ['Compiled-smoke candidateRunId differs from candidate build.','ACL promotion audit is not V75 same-run evidence.','ACL promotion audit is not bound to the exact compiled-smoke evidence.']:
    if token not in seal: raise SystemExit('FAIL — signed sealer ACL/run check missing: '+token)
print('OK — V76 ACL promotion is semantically revalidated as exact 46-command same-run evidence, not trusted by hash alone.')
