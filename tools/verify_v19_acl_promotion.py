#!/usr/bin/env python3
from __future__ import annotations
import hashlib, importlib.util, json, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
TOOL=ROOT/'tools/promote_acl_from_evidence.py'
spec=importlib.util.spec_from_file_location('aclprom',TOOL); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
commands=mod.commands()
if len(commands)!=46: raise SystemExit('FAIL — expected 46 commands')
with tempfile.TemporaryDirectory(prefix='borion-acl-v19-') as td:
    td=Path(td); lock=td/'Cargo.lock'; lock.write_text('# synthetic lock\n',encoding='utf-8')
    prov={'cargoLockSha256':hashlib.sha256(lock.read_bytes()).hexdigest(),'contractVectorSha256':mod.sha(mod.VECTORS),'nativeMatrixSha256':mod.sha(mod.MATRIX)}
    good={'evidenceVersion':3,'status':'compiled-contract-v4-passed-not-full-oracle-equality','pythonOracleContractV4VerifiedInPipeline':True,'compiledSmokePassedCommandCount':46,'contractV4ParityPassedCommandCount':46,'commands':[{'command':c,'compiledSmoke':'passed','contractV4Parity':'passed'} for c in commands],'provenance':prov}
    errs=mod.validate(good,lock_path=lock)
    if errs: raise SystemExit('FAIL — exact evidence rejected: '+repr(errs))
    bad=json.loads(json.dumps(good)); bad['commands']=bad['commands'][:-1]
    if not mod.validate(bad,lock_path=lock): raise SystemExit('FAIL — missing command evidence accepted')
    bad=json.loads(json.dumps(good)); bad['provenance']['cargoLockSha256']='0'*64
    if not mod.validate(bad,lock_path=lock): raise SystemExit('FAIL — stale Cargo.lock provenance accepted')
    perms=[mod.permission(c) for c in commands]
    if len(perms)!=46 or len(set(perms))!=46 or not all(x.startswith('allow-desktop-') for x in perms): raise SystemExit('FAIL — generated permission identifiers invalid')
ps=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
for needle in ['promote_acl_from_evidence.py','main-capability.pre-promotion.json','acl-promotion.json','Copy-Item -LiteralPath $capabilityBackup -Destination $capability -Force']:
    if needle not in ps: raise SystemExit('FAIL — Windows candidate ACL promotion/restore flow missing: '+needle)
cap=json.loads((ROOT/'native-tauri/capabilities/main.json').read_text(encoding='utf-8'))
if cap.get('permissions')!=['core:default','core:window:allow-close']: raise SystemExit('FAIL — sealed checkpoint capability must remain unpromoted except for close-after-drain authority')
print('OK — V19 ACL promotion: exact 46-command compiled contract evidence + provenance required; candidate promotion is temporary and sealed checkpoint remains minimal-core + close-after-drain only.')
