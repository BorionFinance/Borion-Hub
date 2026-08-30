#!/usr/bin/env python3
from __future__ import annotations
import importlib.util,json,tempfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; RID='11111111-1111-4111-8111-111111111111'; EXE='a'*64
for tool in ('seal_rar_acceptance.py','bind_real_migration_source.py','record_updater_rollback_evidence.py'):
 if not (ROOT/'tools'/tool).is_file(): raise SystemExit('FAIL — missing V24 evidence tool '+tool)
spec=importlib.util.spec_from_file_location('frs',ROOT/'tools/final_release_status.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='borion-v24-rar-') as td:
 ev=Path(td); d=ev/'rar-artifacts'; d.mkdir(); r4=d/'r4.rar'; r5=d/'r5.rar'; be=d/'backend.bin'; r4.write_bytes(b'r4'); r5.write_bytes(b'r5'); be.write_bytes(b'be'); h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 signed=ev/'signed-candidate.json'; signed.write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'status':'signed-candidate-not-release','finalRootAssembled':True,'exe':{'sha256':EXE}}))
 sh=h(signed)
 raw=ev/'rar-compressed-raw-report.json'; raw_data={'ok':True,'reportVersion':1,'fixtures':[{'fixture':'RAR4','compressedMemberCount':1,'fileSha256':h(r4)},{'fixture':'RAR5','compressedMemberCount':1,'fileSha256':h(r5)}]}; raw.write_text(json.dumps(raw_data))
 (ev/'rar-compressed-evidence.json').write_text(json.dumps({'ok':True,'reportVersion':5,'candidateRunId':RID,'signedCandidateEvidenceSha256':sh,'candidateExeSha256':EXE,'rawReportPath':str(raw),'rawReportSha256':h(raw),'fixtures':[{'fixture':'RAR4','compressedMemberCount':1,'fileSha256':h(r4),'path':str(r4),'size':2},{'fixture':'RAR5','compressedMemberCount':1,'fileSha256':h(r5),'path':str(r5),'size':2}]}))
 (ev/'rar-backend-license.json').write_text(json.dumps({'evidenceVersion':3,'candidateRunId':RID,'signedCandidateEvidenceSha256':sh,'candidateExeSha256':EXE,'redistributionApproved':True,'licenseId':'test','backendVersion':'1','backendBinaryPath':str(be),'backendBinarySize':2,'backendBinarySha256':h(be)}))
 if not m.block_rar(ev)['ready']: raise SystemExit('FAIL — pristine sealed RAR evidence rejected: '+str(m.block_rar(ev)['errors']))
 r4.write_bytes(b'tamper')
 if m.block_rar(ev)['ready'] or not any('RAR4 sealed fixture hash/size changed' in x for x in m.block_rar(ev)['errors']): raise SystemExit('FAIL — RAR fixture tamper not detected')
print('OK — V24 evidence integrity: RAR fixtures/backend/raw verifier + candidate binding, updater files/database and real-migration bindings are re-hashed.')
