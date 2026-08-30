#!/usr/bin/env python3
from __future__ import annotations
import argparse, hashlib, importlib.util, json, os, platform, shutil, subprocess, uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
MATRIX=ROOT/'release/NATIVE_PORT_MATRIX.json'
WINDOWS_MATRIX=ROOT/'release/WINDOWS_ACCEPTANCE_MATRIX.json'
_PE_SPEC=importlib.util.spec_from_file_location('borion_pe_identity',ROOT/'tools/pe_authenticode_content_hash.py')
_PE=importlib.util.module_from_spec(_PE_SPEC); _PE_SPEC.loader.exec_module(_PE)
_SRC_SPEC=importlib.util.spec_from_file_location('borion_source_provenance',ROOT/'tools/build_source_provenance.py')
_SRC=importlib.util.module_from_spec(_SRC_SPEC); _SRC_SPEC.loader.exec_module(_SRC)
_BASE_SPEC=importlib.util.spec_from_file_location('borion_checkpoint_baseline',ROOT/'tools/verify_release_source_baseline.py')
_BASE=importlib.util.module_from_spec(_BASE_SPEC); _BASE_SPEC.loader.exec_module(_BASE)

def read(path:Path)->dict:
    try: return json.loads(path.read_text(encoding='utf-8-sig'))
    except Exception as e: raise ValueError(f'{path.name}: {type(e).__name__}: {e}')

def sha(path:Path)->str:
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()

def canonical_run_id(value)->str|None:
    try: return str(uuid.UUID(str(value)))
    except Exception: return None

def semver_from_text(value)->str|None:
    import re
    m=re.search(r'(\d+\.\d+\.\d+)',str(value or ''))
    return m.group(1) if m else None

def confined_file(path_value, root:Path)->tuple[Path|None,str|None]:
    try:
        p=Path(str(path_value or '')).resolve()
        r=root.resolve()
        p.relative_to(r)
    except Exception:
        return None,'path escapes evidence directory'
    if not p.is_file(): return None,'file missing'
    return p,None

def verify_artifact_record(record:dict, evidence_dir:Path, label:str)->list[str]:
    errs=[]; p,e=confined_file(record.get('path'),evidence_dir)
    if e: return [f'{label} {e}']
    if record.get('sha256')!=sha(p): errs.append(f'{label} SHA-256 changed')
    if int(record.get('size') or -1)!=p.stat().st_size: errs.append(f'{label} size changed')
    return errs


def verify_pe_content_record(record:dict, evidence_dir:Path, label:str)->list[str]:
    p,e=confined_file(record.get('path'),evidence_dir)
    if e: return [f'{label} {e}']
    try: actual=_PE.evidence(p).get('unsignedContentSha256')
    except Exception as exc: return [f'{label} PE content fingerprint unreadable: {exc}']
    expected=record.get('unsignedContentSha256')
    if not expected or expected!=actual: return [f'{label} Authenticode-stable PE content fingerprint changed']
    return []

def verify_live_authenticode(record:dict, evidence_dir:Path, label:str)->list[str]:
    p,e=confined_file(record.get('path'),evidence_dir)
    if e: return [f'{label} {e}']
    if platform.system()!='Windows': return [f'{label} live Authenticode revalidation requires Windows']
    shell=shutil.which('powershell.exe') or shutil.which('pwsh')
    if not shell: return [f'{label} live Authenticode revalidation shell missing']
    q=str(p).replace("'","''")
    script=f"$s=Get-AuthenticodeSignature -LiteralPath '{q}'; [pscustomobject]@{{status=[string]$s.Status;thumbprint=if($s.SignerCertificate){{$s.SignerCertificate.Thumbprint}}else{{$null}};timestampThumbprint=if($s.TimeStamperCertificate){{$s.TimeStamperCertificate.Thumbprint}}else{{$null}}}} | ConvertTo-Json -Compress"
    try:
        proc=subprocess.run([shell,'-NoProfile','-NonInteractive','-Command',script],capture_output=True,text=True,timeout=30)
        if proc.returncode!=0: return [f'{label} live Authenticode command failed']
        live=json.loads(proc.stdout.strip())
    except Exception as exc: return [f'{label} live Authenticode revalidation failed: {type(exc).__name__}']
    if live.get('status')!='Valid': return [f'{label} live Authenticode status is not Valid']
    if not record.get('certificateThumbprint') or live.get('thumbprint')!=record.get('certificateThumbprint'): return [f'{label} live signer certificate thumbprint differs from sealed evidence']
    if not record.get('timestampCertificateThumbprint') or live.get('timestampThumbprint')!=record.get('timestampCertificateThumbprint'): return [f'{label} live trusted timestamp certificate differs from sealed evidence']
    return []

def expected_commands()->list[str]:
    d=read(MATRIX); out=[str(x['command']) for x in d.get('commands') or []]
    if d.get('contractVersion')!=4 or len(out)!=46 or len(set(out))!=46: raise ValueError('native matrix is not exact contract-v4/46')
    return out

def windows_matrix_rows()->dict[str,dict]:
    data=read(WINDOWS_MATRIX); rows=data.get('tests') or []
    return {str(x.get('id')):x for x in rows if isinstance(x,dict)}

def _is_reparse_or_link(path:Path)->bool:
    try:
        if path.is_symlink(): return True
        st=path.stat(follow_symlinks=False)
        return bool(getattr(st,'st_file_attributes',0) & 0x400)
    except OSError:
        return True

def closure_records(ev:Path)->tuple[list[dict],list[str]]:
    ev=ev.resolve(); rows=[]; errors=[]
    if not ev.is_dir(): return [],['evidence directory missing']
    def walk(directory:Path)->None:
        try:
            entries=sorted(os.scandir(directory),key=lambda e:e.name)
        except OSError as exc:
            errors.append(f'cannot enumerate final evidence root entry: {directory}: {type(exc).__name__}'); return
        for ent in entries:
            p=Path(ent.path); rel=p.relative_to(ev).as_posix()
            if rel=='release-evidence-manifest.json': continue
            if _is_reparse_or_link(p):
                errors.append('reparse/symlink entry forbidden in final evidence root: '+rel); continue
            try:
                if ent.is_dir(follow_symlinks=False): walk(p); continue
                if not ent.is_file(follow_symlinks=False):
                    errors.append('non-regular entry forbidden in final evidence root: '+rel); continue
                st=ent.stat(follow_symlinks=False)
                if int(getattr(st,'st_nlink',1) or 1)!=1:
                    errors.append('hardlinked regular file forbidden in final evidence root: '+rel); continue
                rows.append({'path':rel,'size':st.st_size,'sha256':sha(p)})
            except OSError as exc:
                errors.append(f'cannot inspect final evidence root entry {rel}: {type(exc).__name__}')
    walk(ev)
    rows.sort(key=lambda x:x['path'])
    return rows,errors

def closure_tree_hash(rows:list[dict])->str:
    raw=json.dumps(rows,ensure_ascii=False,separators=(',',':'),sort_keys=True).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()

def verify_closure_manifest(ev:Path)->list[str]:
    ev=ev.resolve(); mp=ev/'release-evidence-manifest.json'; errs=[]
    if not os.path.lexists(mp): return ['release-evidence-manifest.json missing']
    if _is_reparse_or_link(mp): return ['release-evidence-manifest.json itself must be a regular non-link/non-reparse file']
    if not mp.is_file(): return ['release-evidence-manifest.json is not a regular file']
    try:
        st=mp.stat(follow_symlinks=False)
        if int(getattr(st,'st_nlink',1) or 1)!=1: return ['release-evidence-manifest.json itself must not be hardlinked']
    except OSError as exc:
        return [f'release-evidence-manifest.json cannot be inspected: {type(exc).__name__}']
    try:m=read(mp)
    except ValueError as exc:return [str(exc)]
    if m.get('manifestVersion')!=1: errs.append('release evidence manifest version invalid')
    signed=ev/'signed-candidate.json'
    if not signed.is_file(): errs.append('release evidence manifest lacks signed-candidate.json')
    else:
        sd=read(signed); rid=canonical_run_id(sd.get('candidateRunId'))
        if not rid or canonical_run_id(m.get('candidateRunId'))!=rid: errs.append('release evidence manifest candidateRunId differs from signed candidate')
        if m.get('signedCandidateEvidenceSha256')!=sha(signed): errs.append('release evidence manifest signed-candidate hash differs')
    rows,scan_errors=closure_records(ev); errs.extend(scan_errors)
    if m.get('files')!=rows: errs.append('release evidence manifest file set/hash/size differs from final root')
    if int(m.get('fileCount') or -1)!=len(rows): errs.append('release evidence manifest fileCount differs')
    if m.get('treeSha256')!=closure_tree_hash(rows): errs.append('release evidence manifest treeSha256 differs')
    return errs

def block_native(ev:Path)->dict:
    errs=[]; p=ev/'compiled-command-smoke.json'; c=ev/'candidate-build.json'
    if not p.is_file(): errs.append('compiled-command-smoke.json missing')
    if not c.is_file(): errs.append('candidate-build.json missing')
    passed=0
    if not errs:
        e=read(p); cand=read(c); expected=expected_commands(); rows=e.get('commands') or []
        if cand.get('evidenceVersion')!=4 or cand.get('status')!='candidate-not-release': errs.append('candidate-build status/version invalid')
        candidate_run=canonical_run_id(cand.get('candidateRunId'))
        if not candidate_run: errs.append('candidate-build candidateRunId invalid')
        if canonical_run_id(e.get('candidateRunId'))!=candidate_run: errs.append('compiled-smoke candidateRunId differs from candidate build')
        found=[x.get('command') for x in rows if isinstance(x,dict)]
        if e.get('status')!='compiled-contract-v4-passed-not-full-oracle-equality': errs.append('compiled evidence status invalid')
        if e.get('pythonOracleContractV4VerifiedInPipeline') is not True: errs.append('same-run Python oracle verification missing')
        if e.get('compiledSmokePassedCommandCount')!=46 or e.get('contractV4ParityPassedCommandCount')!=46: errs.append('compiled/contract command counts are not 46/46')
        if e.get('negativeContractV4PassedCaseCount')!=20 or e.get('negativeContractV4RequiredCaseCount')!=20: errs.append('negative contract-v4 cases are not 20/20')
        if found!=expected: errs.append('compiled evidence command set/order differs from matrix')
        if any(x.get('compiledSmoke')!='passed' or x.get('contractV4Parity')!='passed' for x in rows if isinstance(x,dict)): errs.append('per-command compiled/contract status incomplete')
        prov=e.get('provenance') or {}; lockhash=cand.get('cargoLockSha256'); core_lockhash=cand.get('nativeRustCargoLockSha256')
        if not lockhash or prov.get('cargoLockSha256')!=lockhash: errs.append('native-tauri/Cargo.lock provenance differs from candidate build')
        if not core_lockhash or prov.get('nativeRustCargoLockSha256')!=core_lockhash: errs.append('native-rust/Cargo.lock provenance differs from candidate build')
        if cand.get('compiledCommandSmokeEvidenceSha256')!=sha(p): errs.append('candidate-build is not bound to the exact compiled-command-smoke.json')
        baseline=ev/'checkpoint-source-baseline.json'; source_prov=ev/'build-source-provenance.json'; preflight=ev/'native-build-preflight.json'
        if not baseline.is_file(): errs.append('checkpoint-source-baseline.json missing')
        else:
            if cand.get('checkpointSourceBaselineEvidenceSha256')!=sha(baseline): errs.append('candidate-build is not bound to exact checkpoint-source-baseline.json')
            baseline_data=read(baseline)
            if canonical_run_id(baseline_data.get('candidateRunId'))!=candidate_run: errs.append('checkpoint source baseline candidateRunId differs from candidate build')
            errs.extend('checkpoint source baseline drift: '+x for x in _BASE.verify_report(baseline_data))
        if not source_prov.is_file(): errs.append('build-source-provenance.json missing')
        else:
            if cand.get('sourceProvenanceEvidenceSha256')!=sha(source_prov): errs.append('candidate-build is not bound to exact build-source-provenance.json')
            source_data=read(source_prov)
            if canonical_run_id(source_data.get('candidateRunId'))!=candidate_run: errs.append('source provenance candidateRunId differs from candidate build')
            lock_rows=[x for x in (source_data.get('files') or []) if x.get('path')=='native-tauri/Cargo.lock']
            core_lock_rows=[x for x in (source_data.get('files') or []) if x.get('path')=='native-rust/Cargo.lock']
            if len(lock_rows)!=1 or lock_rows[0].get('sha256')!=cand.get('cargoLockSha256'): errs.append('source provenance native-tauri/Cargo.lock differs from candidate build')
            if len(core_lock_rows)!=1 or core_lock_rows[0].get('sha256')!=cand.get('nativeRustCargoLockSha256'): errs.append('source provenance native-rust/Cargo.lock differs from candidate build')
            src_errors=_SRC.verify(source_data,True)
            errs.extend('source provenance drift: '+x for x in src_errors)
        if not preflight.is_file(): errs.append('native-build-preflight.json missing')
        else:
            if cand.get('nativeBuildPreflightEvidenceSha256')!=sha(preflight): errs.append('candidate-build is not bound to exact native-build-preflight.json')
            pre=read(preflight)
            locks=pre.get('cargoLocks') or {}; tauri_state=locks.get('nativeTauri') or {}; core_state=locks.get('nativeRust') or {}; tauri_lock=tauri_state.get('present'); core_lock=core_state.get('present')
            if pre.get('reportVersion')!=4 or pre.get('ready') is not True or pre.get('platform')!='Windows' or pre.get('blockers') not in ([],None) or (pre.get('frozenProject') or {}).get('ok') is not True or tauri_lock is not True or core_lock is not True or tauri_state.get('valid') is not True or core_state.get('valid') is not True: errs.append('native build preflight was not ready on Windows with both Cargo.lock files')
            if tauri_state.get('sha256')!=cand.get('cargoLockSha256') or cand.get('preflightCargoLockSha256')!=cand.get('cargoLockSha256'): errs.append('native-tauri/Cargo.lock hash differs from same-run ready preflight')
            if core_state.get('sha256')!=cand.get('nativeRustCargoLockSha256') or cand.get('preflightNativeRustCargoLockSha256')!=cand.get('nativeRustCargoLockSha256'): errs.append('native-rust/Cargo.lock hash differs from same-run ready preflight')
            toolchain=cand.get('toolchainVersions') or {}; tools=pre.get('tools') or {}
            expected_toolchain={
                'rustc':(tools.get('rustc') or {}).get('version'),
                'cargo':(tools.get('cargo') or {}).get('version'),
                'tauriCli':(tools.get('tauri-cli') or {}).get('version'),
                'cargoAudit':(tools.get('cargo-audit') or {}).get('version'),
            }
            if toolchain!=expected_toolchain: errs.append('candidate toolchain versions differ from frozen same-run preflight')
            expected_exec={
                'rustc':{'path':(tools.get('rustc') or {}).get('path'),'sha256':(tools.get('rustc') or {}).get('sha256')},
                'cargo':{'path':(tools.get('cargo') or {}).get('path'),'sha256':(tools.get('cargo') or {}).get('sha256')},
                'rustup':{'path':(tools.get('rustup') or {}).get('path'),'sha256':(tools.get('rustup') or {}).get('sha256')},
                'cl':{'path':(tools.get('cl') or {}).get('path'),'sha256':(tools.get('cl') or {}).get('sha256')},
                'link':{'path':(tools.get('link') or {}).get('path'),'sha256':(tools.get('link') or {}).get('sha256')},
                'rc':{'path':(tools.get('rc') or {}).get('path'),'sha256':(tools.get('rc') or {}).get('sha256')},
                'mt':{'path':(tools.get('mt') or {}).get('path'),'sha256':(tools.get('mt') or {}).get('sha256')},
                'tauriCli':{'path':(tools.get('tauri-cli') or {}).get('path'),'sha256':(tools.get('tauri-cli') or {}).get('sha256')},
                'cargoAudit':{'path':(tools.get('cargo-audit') or {}).get('path'),'sha256':(tools.get('cargo-audit') or {}).get('sha256')},
            }
            if cand.get('toolchainExecutables')!=expected_exec: errs.append('candidate tool executable identities differ from frozen same-run preflight')
            release_policy=pre.get('releaseEnvironmentPolicy') or {}
            if release_policy.get('policyVersion')!=1 or release_policy.get('clean') is not True or release_policy.get('forbiddenEnvironmentOverrides') not in ([],None) or release_policy.get('cargoConfigurationFiles') not in ([],None) or not re.fullmatch(r'[0-9a-f]{64}',str(release_policy.get('environmentContextSha256') or '')): errs.append('native preflight release environment/config policy is not clean V1 evidence')
            if cand.get('releaseEnvironmentPolicy')!=release_policy: errs.append('candidate release environment/config policy differs from frozen same-run preflight')
            if cand.get('forbiddenCargoEnvironmentOverrides') not in ([],None): errs.append('candidate build accepted forbidden Cargo/Rust environment overrides')
            py_identity=cand.get('pythonInterpreter') or {}
            if not py_identity.get('path') or not isinstance(py_identity.get('version'),str) or not py_identity.get('version','').startswith('Python ') or not re.fullmatch(r'[0-9a-f]{64}',str(py_identity.get('sha256') or '')): errs.append('candidate Python interpreter identity missing or invalid')
            raw_versions={'rustc':cand.get('rustc'),'cargo':cand.get('cargo'),'tauriCli':cand.get('tauri'),'cargoAudit':cand.get('cargoAuditVersion')}
            for key,raw in raw_versions.items():
                if semver_from_text(raw)!=toolchain.get(key): errs.append(f'candidate {key} version output differs from toolchain continuity record')
        auditp=ev/'cargo-audit.json'
        if not auditp.is_file(): errs.append('cargo-audit.json missing')
        else:
            if cand.get('cargoAuditEvidenceSha256')!=sha(auditp): errs.append('candidate-build is not bound to exact cargo-audit.json')
            try: audit=read(auditp)
            except ValueError as exc: errs.append('cargo audit evidence unreadable: '+str(exc)); audit={}
            vulns=audit.get('vulnerabilities') or {}
            if vulns.get('found') is not False or int(vulns.get('count') or 0)!=0: errs.append('cargo audit does not prove zero vulnerable dependencies')
            if not cand.get('cargoAuditVersion'): errs.append('candidate-build cargo-audit version missing')
        auditerr=ev/'cargo-audit.stderr.txt'
        if not auditerr.is_file(): errs.append('cargo-audit.stderr.txt missing')
        elif cand.get('cargoAuditStderrSha256')!=sha(auditerr): errs.append('candidate-build is not bound to exact cargo-audit.stderr.txt')
        core_auditp=ev/'cargo-audit-native-rust.json'
        if not core_auditp.is_file(): errs.append('cargo-audit-native-rust.json missing')
        else:
            if cand.get('nativeRustCargoAuditEvidenceSha256')!=sha(core_auditp): errs.append('candidate-build is not bound to exact cargo-audit-native-rust.json')
            try: core_audit=read(core_auditp)
            except ValueError as exc: errs.append('native-rust cargo audit evidence unreadable: '+str(exc)); core_audit={}
            core_vulns=core_audit.get('vulnerabilities') or {}
            if core_vulns.get('found') is not False or int(core_vulns.get('count') or 0)!=0: errs.append('native-rust cargo audit does not prove zero vulnerable dependencies')
        core_auditerr=ev/'cargo-audit-native-rust.stderr.txt'
        if not core_auditerr.is_file(): errs.append('cargo-audit-native-rust.stderr.txt missing')
        elif cand.get('nativeRustCargoAuditStderrSha256')!=sha(core_auditerr): errs.append('candidate-build is not bound to exact cargo-audit-native-rust.stderr.txt')
        acl=ev/'acl-promotion.json'
        if not acl.is_file(): errs.append('acl-promotion.json missing')
        else:
            acl_hash=sha(acl)
            if cand.get('aclPromotionEvidenceSha256')!=acl_hash: errs.append('candidate-build is not bound to the exact acl-promotion.json')
            audit=read(acl); expected_permissions=['allow-'+c.replace('_','-') for c in expected]
            if audit.get('promotionVersion')!=2: errs.append('ACL promotion audit version invalid')
            if canonical_run_id(audit.get('candidateRunId'))!=candidate_run: errs.append('ACL promotion candidateRunId differs from candidate build')
            if audit.get('status')!='acl-promoted-from-compiled-contract-v4-evidence': errs.append('ACL promotion status invalid')
            if audit.get('evidenceSha256')!=sha(p): errs.append('ACL promotion is not bound to exact compiled-command-smoke.json')
            if audit.get('commandCount')!=46 or audit.get('permissions')!=expected_permissions: errs.append('ACL promotion semantic permission set is not exact 46-command contract')
        if prov.get('contractVectorSha256')!=sha(ROOT/'port-contract/core-v6-vectors.json'): errs.append('contract-vector provenance drift')
        if prov.get('nativeMatrixSha256')!=sha(MATRIX): errs.append('native-matrix provenance drift')
        passed=46 if not errs else sum(1 for x in rows if isinstance(x,dict) and x.get('compiledSmoke')=='passed' and x.get('contractV4Parity')=='passed')
    return {'id':'rust-tauri-compiled-parity','ready':not errs,'passedCommands':passed,'requiredCommands':46,'errors':errs}

def block_rar(ev:Path)->dict:
    errs=[]; rp=ev/'rar-compressed-evidence.json'; rawp=ev/'rar-compressed-raw-report.json'; lp=ev/'rar-backend-license.json'; sp=ev/'signed-candidate.json'; proven=0
    signed=read(sp) if sp.is_file() else None
    signed_run=canonical_run_id((signed or {}).get('candidateRunId')); signed_exe=((signed or {}).get('exe') or {}).get('sha256')
    if signed is None or signed.get('evidenceVersion')!=3 or not signed_run or not signed_exe: errs.append('RAR proof lacks valid final-root signed-candidate binding')
    if not rp.is_file(): errs.append('rar-compressed-evidence.json missing')
    if not rawp.is_file(): errs.append('rar-compressed-raw-report.json missing')
    if not lp.is_file(): errs.append('rar-backend-license.json missing')
    raw=None
    if rawp.is_file():
        raw=read(rawp)
        if raw.get('ok') is not True or raw.get('reportVersion')!=1: errs.append('raw compressed-RAR verifier report invalid')
    if rp.is_file():
        r=read(rp); fs=r.get('fixtures') or []
        if r.get('reportVersion')!=5: errs.append('sealed RAR report version invalid')
        if signed is not None:
            if canonical_run_id(r.get('candidateRunId'))!=signed_run or r.get('signedCandidateEvidenceSha256')!=sha(sp) or r.get('candidateExeSha256')!=signed_exe: errs.append('sealed RAR report is not bound to this signed candidate')
        raw_ref,e=confined_file(r.get('rawReportPath'),ev)
        if e: errs.append('raw RAR report '+e)
        elif raw_ref!=rawp.resolve(): errs.append('sealed RAR report does not point to final-root raw verifier report')
        elif r.get('rawReportSha256')!=sha(raw_ref): errs.append('raw RAR verifier report hash changed')
        for name in ('RAR4','RAR5'):
            rows=[x for x in fs if x.get('fixture')==name and int(x.get('compressedMemberCount') or 0)>0 and x.get('fileSha256')]
            if rows:
                row=rows[0]; p,e=confined_file(row.get('path'),ev)
                if e: errs.append(f'{name} sealed fixture {e}')
                elif row.get('fileSha256')!=sha(p) or int(row.get('size') or -1)!=p.stat().st_size: errs.append(f'{name} sealed fixture hash/size changed')
                else:
                    if raw is not None:
                        raw_rows=[x for x in (raw.get('fixtures') or []) if x.get('fixture')==name]
                        if len(raw_rows)!=1 or raw_rows[0].get('fileSha256')!=row.get('fileSha256') or int(raw_rows[0].get('compressedMemberCount') or 0)!=int(row.get('compressedMemberCount') or 0): errs.append(f'{name} sealed evidence differs from raw verifier report')
                        else: proven+=1
                    else: errs.append(f'{name} raw verifier provenance missing')
            else: errs.append(f'{name} real compressed fixture evidence missing')
        if r.get('ok') is not True: errs.append('RAR compressed report not ok')
    if lp.is_file():
        l=read(lp); p,e=confined_file(l.get('backendBinaryPath'),ev)
        if l.get('evidenceVersion')!=3 or l.get('redistributionApproved') is not True or not l.get('backendVersion') or not l.get('backendBinarySha256') or not l.get('licenseId'): errs.append('RAR backend version/hash/license approval incomplete')
        if signed is not None and (canonical_run_id(l.get('candidateRunId'))!=signed_run or l.get('signedCandidateEvidenceSha256')!=sha(sp) or l.get('candidateExeSha256')!=signed_exe): errs.append('RAR backend/license evidence is not bound to this signed candidate')
        if e: errs.append('RAR backend '+e)
        elif l.get('backendBinarySha256')!=sha(p) or int(l.get('backendBinarySize') or -1)!=p.stat().st_size: errs.append('RAR backend binary hash/size changed')
    return {'id':'rar-compressed-windows','ready':not errs,'provenFixtures':proven,'requiredFixtures':2,'errors':errs}

def block_windows(ev:Path)->dict:
    errs=[]; wp=ev/'windows-acceptance-results.json'; sp=ev/'signed-candidate.json'; mp=ev/'machine-build-evidence.json'; up=ev/'updater-rollback-evidence.json'; passed=0
    for p in (wp,sp,mp,up):
        if not p.is_file(): errs.append(p.name+' missing')
    signed=None
    if sp.is_file():
        signed=read(sp)
        if signed.get('evidenceVersion')!=3 or signed.get('status')!='signed-candidate-not-release': errs.append('signed candidate status/version invalid')
        signed_run=canonical_run_id(signed.get('candidateRunId'))
        if not signed_run: errs.append('signed candidate candidateRunId invalid')
        if signed.get('finalRootAssembled') is not True: errs.append('signed candidate was not assembled as a self-contained final evidence root')
        if signed.get('sameSignerCertificate') is not True: errs.append('signed candidate does not prove one signer certificate for EXE + installer')
        if signed.get('trustedTimestampPresent') is not True: errs.append('signed candidate does not prove trusted timestamps')
        root_candidate=ev/'candidate-build.json'
        if root_candidate.is_file() and signed.get('sourceCandidateBuildEvidenceSha256')!=sha(root_candidate):
            errs.append('signed candidate is not bound to the exact root candidate-build.json')
        signed_records={}
        for label in ('exe','installer'):
            rec=signed.get(label) or {}; signed_records[label]=rec; errs+=verify_artifact_record(rec,ev,f'signed {label}'); errs+=verify_pe_content_record(rec,ev,f'signed {label}'); errs+=verify_live_authenticode(rec,ev,f'signed {label}')
            if rec.get('signatureStatus')!='Valid': errs.append(f'signed {label} Authenticode status is not Valid')
            if not rec.get('certificateThumbprint'): errs.append(f'signed {label} signer thumbprint missing')
            if not rec.get('timestampCertificateThumbprint'): errs.append(f'signed {label} trusted timestamp thumbprint missing')
        exeth=(signed_records.get('exe') or {}).get('certificateThumbprint'); instth=(signed_records.get('installer') or {}).get('certificateThumbprint')
        if not exeth or exeth!=instth or signed.get('signerCertificateThumbprint')!=exeth: errs.append('signed EXE/installer signer certificate identity differs')
        if signed.get('candidateIdentityMatched') is not True: errs.append('signed candidate lacks PE content identity proof')
        if Path(str((signed.get('exe') or {}).get('path') or '')).resolve()!=(ev/'artifacts/borion-finance.exe').resolve(): errs.append('signed EXE path is not exact final-root artifacts/borion-finance.exe')
        if Path(str((signed.get('installer') or {}).get('path') or '')).resolve()!=(ev/'artifacts/borion-finance-setup.exe').resolve(): errs.append('signed installer path is not exact final-root artifacts/borion-finance-setup.exe')
        source,e=confined_file(signed.get('sourceCandidateBuildEvidencePath'),ev)
        if e: errs.append('source candidate-build evidence '+e)
        elif source!= (ev/'candidate-build.json').resolve(): errs.append('signed candidate source path is not final-root candidate-build.json')
        else:
            if signed.get('sourceCandidateBuildEvidenceSha256')!=sha(source): errs.append('source candidate-build evidence SHA changed')
            else:
                source_candidate=read(source)
                if source_candidate.get('evidenceVersion')!=4 or source_candidate.get('status')!='candidate-not-release': errs.append('source candidate-build status/version invalid')
                if canonical_run_id(source_candidate.get('candidateRunId'))!=signed_run: errs.append('signed candidate candidateRunId differs from source candidate')
                if signed.get('cargoLockSha256')!=source_candidate.get('cargoLockSha256'): errs.append('signed candidate native-tauri/Cargo.lock binding differs from source candidate')
                if signed.get('nativeRustCargoLockSha256')!=source_candidate.get('nativeRustCargoLockSha256'): errs.append('signed candidate native-rust/Cargo.lock binding differs from source candidate')
                if signed.get('compiledCommandSmokeEvidenceSha256')!=source_candidate.get('compiledCommandSmokeEvidenceSha256'): errs.append('signed candidate compiled-smoke binding differs from source candidate')
                if signed.get('aclPromotionEvidenceSha256')!=source_candidate.get('aclPromotionEvidenceSha256'): errs.append('signed candidate ACL-audit binding differs from source candidate')
                if signed.get('checkpointSourceBaselineEvidenceSha256')!=source_candidate.get('checkpointSourceBaselineEvidenceSha256'): errs.append('signed candidate checkpoint-source-baseline binding differs from source candidate')
                if signed.get('sourceProvenanceEvidenceSha256')!=source_candidate.get('sourceProvenanceEvidenceSha256'): errs.append('signed candidate source-provenance binding differs from source candidate')
                if signed.get('nativeBuildPreflightEvidenceSha256')!=source_candidate.get('nativeBuildPreflightEvidenceSha256'): errs.append('signed candidate native-preflight binding differs from source candidate')
                if signed.get('cargoAuditEvidenceSha256')!=source_candidate.get('cargoAuditEvidenceSha256'): errs.append('signed candidate cargo-audit binding differs from source candidate')
                if signed.get('cargoAuditStderrSha256')!=source_candidate.get('cargoAuditStderrSha256'): errs.append('signed candidate cargo-audit stderr binding differs from source candidate')
                if signed.get('nativeRustCargoAuditEvidenceSha256')!=source_candidate.get('nativeRustCargoAuditEvidenceSha256'): errs.append('signed candidate native-rust cargo-audit binding differs from source candidate')
                if signed.get('nativeRustCargoAuditStderrSha256')!=source_candidate.get('nativeRustCargoAuditStderrSha256'): errs.append('signed candidate native-rust cargo-audit stderr binding differs from source candidate')
                if signed.get('cargoAuditVersion')!=source_candidate.get('cargoAuditVersion'): errs.append('signed candidate cargo-audit version differs from source candidate')
                if signed.get('toolchainVersions')!=source_candidate.get('toolchainVersions'): errs.append('signed candidate toolchain-version binding differs from source candidate')
                if signed.get('pythonInterpreter')!=source_candidate.get('pythonInterpreter'): errs.append('signed candidate Python-interpreter binding differs from source candidate')
                if signed.get('toolchainExecutables')!=source_candidate.get('toolchainExecutables'): errs.append('signed candidate tool-executable binding differs from source candidate')
                if signed.get('releaseEnvironmentPolicy')!=source_candidate.get('releaseEnvironmentPolicy'): errs.append('signed candidate release-environment binding differs from source candidate')
                for field,name in [('compiledCommandSmokeEvidence','compiled-command-smoke.json'),('aclPromotionEvidence','acl-promotion.json'),('checkpointSourceBaselineEvidence','checkpoint-source-baseline.json'),('sourceProvenanceEvidence','build-source-provenance.json'),('nativeBuildPreflightEvidence','native-build-preflight.json'),('cargoAuditEvidence','cargo-audit.json'),('cargoAuditStderrEvidence','cargo-audit.stderr.txt'),('nativeRustCargoAuditEvidence','cargo-audit-native-rust.json'),('nativeRustCargoAuditStderrEvidence','cargo-audit-native-rust.stderr.txt')]:
                    pp,pe=confined_file(signed.get(field),ev)
                    if pe: errs.append(f'signed candidate {field} {pe}')
                    elif pp!=(ev/name).resolve(): errs.append(f'signed candidate {field} is not final-root {name}')
                for label in ('exe','installer'):
                    before=(source_candidate.get(label) or {}).get('unsignedContentSha256')
                    after=(signed.get(label) or {}).get('unsignedContentSha256')
                    if not before or before!=after: errs.append(f'signed {label} PE content differs from build candidate')
    if wp.is_file():
        w=read(wp); rows=w.get('tests') or []; ids=[x.get('id') for x in rows]
        if w.get('resultsVersion')!=3: errs.append('WIN ledger version invalid')
        if w.get('matrixSha256')!=sha(WINDOWS_MATRIX): errs.append('WIN ledger matrix SHA-256 differs from current acceptance matrix')
        if signed is not None and canonical_run_id(w.get('candidateRunId'))!=canonical_run_id(signed.get('candidateRunId')): errs.append('WIN ledger candidateRunId differs from signed candidate')
        if ids!=[f'WIN-{i:02d}' for i in range(1,21)]: errs.append('WIN result ids/order drift')
        passed=sum(x.get('status')=='passed' for x in rows)
        if passed!=20 or int(w.get('pendingCount') or 0)!=0 or int(w.get('failedCount') or 0)!=0: errs.append(f'Windows acceptance is {passed}/20')
        if any(not x.get('evidence') for x in rows if x.get('status')=='passed'): errs.append('one or more passed WIN items lack hashed evidence')
        used_paths={}
        for row in rows:
            if row.get('status')!='passed': continue
            for item in row.get('evidence') or []:
                ep,e=confined_file(item.get('path'),ev)
                if e: errs.append(f"{row.get('id')} evidence {e}"); continue
                if not ep.name.upper().startswith(str(row.get('id'))): errs.append(f"{row.get('id')} evidence filename does not begin with its WIN id")
                prior=used_paths.get(ep)
                if prior and prior!=row.get('id'): errs.append(f"{row.get('id')} reuses evidence file already assigned to {prior}")
                used_paths[ep]=row.get('id')
                if item.get('sha256')!=sha(ep) or int(item.get('size') or -1)!=ep.stat().st_size: errs.append(f"{row.get('id')} evidence hash/size changed after recording")
            rid=str(row.get('id')); receipt=row.get('receipt') or {}; rp,re=confined_file(receipt.get('path'),ev)
            if re: errs.append(f'{rid} receipt {re}')
            elif rp!=(ev/f'{rid}-receipt.json').resolve(): errs.append(f'{rid} receipt path is not exact final-root receipt')
            elif receipt.get('sha256')!=sha(rp) or int(receipt.get('size') or -1)!=rp.stat().st_size: errs.append(f'{rid} receipt hash/size changed')
            else:
                rr=read(rp); matrix_row=windows_matrix_rows().get(rid) or {}
                if rr.get('receiptVersion')!=1 or rr.get('testId')!=rid: errs.append(f'{rid} receipt schema/id invalid')
                if signed is not None and canonical_run_id(rr.get('candidateRunId'))!=canonical_run_id(signed.get('candidateRunId')): errs.append(f'{rid} receipt candidateRunId differs from signed candidate')
                if rr.get('matrixSha256')!=sha(WINDOWS_MATRIX): errs.append(f'{rid} receipt matrix SHA differs')
                if signed is not None and (rr.get('candidateBuildSha256')!=(signed.get('exe') or {}).get('sha256') or rr.get('installerSha256')!=(signed.get('installer') or {}).get('sha256')): errs.append(f'{rid} receipt artifact binding differs from signed candidate')
                if mp.is_file() and rr.get('machineEvidenceSha256')!=sha(mp): errs.append(f'{rid} receipt machine evidence binding differs')
                if sp.is_file() and rr.get('candidateBuildEvidenceSha256')!=sha(sp): errs.append(f'{rid} receipt signed-candidate binding differs')
                if rr.get('evidenceRequirement')!=matrix_row.get('evidenceRequired'): errs.append(f'{rid} receipt evidence requirement differs from matrix')
                raw=[x for x in (row.get('evidence') or []) if Path(str(x.get('path') or '')).resolve()!=rp]
                if rr.get('rawEvidence')!=raw: errs.append(f'{rid} receipt raw-evidence manifest differs from ledger')
    if signed is not None and mp.is_file() and wp.is_file():
        m=read(mp); w=read(wp); exe=(signed.get('exe') or {}); inst=(signed.get('installer') or {})
        if m.get('evidenceVersion')!=3: errs.append('machine evidence version invalid')
        if canonical_run_id(m.get('candidateRunId'))!=canonical_run_id(signed.get('candidateRunId')): errs.append('machine evidence candidateRunId differs from signed candidate')
        if m.get('signedCandidateEvidenceSha256')!=sha(sp): errs.append('machine evidence is not bound to exact signed-candidate.json')
        ci=m.get('computerInfo') or {}; cip,cie=confined_file(ci.get('path'),ev)
        if cie: errs.append('machine computer-info '+cie)
        elif cip!=(ev/'computer-info.txt').resolve(): errs.append('machine computer-info path is not final-root computer-info.txt')
        elif ci.get('sha256')!=sha(cip) or int(ci.get('size') or -1)!=cip.stat().st_size: errs.append('machine computer-info hash/size changed')
        for label,mrec,srec in [('app',m.get('app') or {},exe),('installer',m.get('installer') or {},inst)]:
            expected_path=(ev/'artifacts'/('borion-finance.exe' if label=='app' else 'borion-finance-setup.exe')).resolve()
            if Path(str(mrec.get('path') or '')).resolve()!=expected_path: errs.append(f'machine evidence {label} path is not exact final-root artifact')
            if mrec.get('signatureStatus')!='Valid': errs.append(f'machine evidence {label} Authenticode status is not Valid')
            if mrec.get('certificateThumbprint')!=srec.get('certificateThumbprint'): errs.append(f'machine evidence {label} signer certificate differs from sealed candidate')
            if mrec.get('timestampCertificateThumbprint')!=srec.get('timestampCertificateThumbprint'): errs.append(f'machine evidence {label} timestamp certificate differs from sealed candidate')
        if (m.get('app') or {}).get('sha256')!=exe.get('sha256') or (m.get('installer') or {}).get('sha256')!=inst.get('sha256'): errs.append('machine evidence artifact hashes differ from signed candidate')
        if w.get('candidateBuildSha256')!=exe.get('sha256') or w.get('installerSha256')!=inst.get('sha256'): errs.append('WIN ledger artifact binding differs from signed candidate')
        if w.get('machineEvidenceSha256')!=sha(mp): errs.append('WIN ledger machine-evidence hash changed after binding')
        if w.get('candidateBuildEvidenceSha256')!=sha(sp): errs.append('WIN ledger signed-candidate evidence hash changed after binding')
    if up.is_file():
        u=read(up)
        if u.get('evidenceVersion')!=4: errs.append('updater evidence version invalid')
        if signed is not None and canonical_run_id(u.get('candidateRunId'))!=canonical_run_id(signed.get('candidateRunId')): errs.append('updater evidence candidateRunId differs from signed candidate')
        if sp.is_file() and u.get('signedCandidateEvidenceSha256')!=sha(sp): errs.append('updater evidence is not bound to the exact signed-candidate.json')
        for key in ('signedUpdateSuccess','interruptedDownloadOldBuildRunnable','interruptedInstallRollbackSucceeded','databaseHashUnchanged'):
            if u.get(key) is not True: errs.append('updater evidence missing '+key)
        expected_updater={'signedUpdateSuccess':'UPD-SIGNED-','interruptedDownload':'UPD-DOWNLOAD-','interruptedInstall':'UPD-INSTALL-'}
        evidence=u.get('evidence') or {}
        if set(evidence)!=set(expected_updater): errs.append('updater evidence scenario set is not exact signed/download/install')
        updater_paths=[]
        for label,prefix in expected_updater.items():
            item=evidence.get(label) or {}; p,e=confined_file(item.get('path'),ev)
            if e: errs.append(f'updater {label} evidence {e}')
            else:
                updater_paths.append(p)
                if not p.name.upper().startswith(prefix): errs.append(f'updater {label} evidence filename lacks required {prefix} prefix')
                if p.stat().st_size<=0: errs.append(f'updater {label} evidence is empty')
                if item.get('sha256')!=sha(p) or int(item.get('size') or -1)!=p.stat().st_size: errs.append(f'updater {label} evidence hash/size changed')
        if len(updater_paths)==3 and len(set(updater_paths))!=3: errs.append('updater scenario evidence files are not distinct')
        dbb=u.get('databaseBefore') or {}; dba=u.get('databaseAfter') or {}; db_paths=[]
        for label,item in [('databaseBefore',dbb),('databaseAfter',dba)]:
            p,e=confined_file(item.get('path'),ev)
            if e: errs.append(f'updater {label} snapshot {e}')
            else:
                db_paths.append(p)
                if item.get('sha256')!=sha(p) or int(item.get('size') or -1)!=p.stat().st_size: errs.append(f'updater {label} hash/size changed')
        if len(db_paths)==2 and db_paths[0]==db_paths[1]: errs.append('updater database before/after snapshot paths are identical')
        if dbb.get('sha256')!=dba.get('sha256'): errs.append('updater database before/after hash differs')
        if signed is not None:
            if u.get('candidateExeSha256')!=(signed.get('exe') or {}).get('sha256') or u.get('installerSha256')!=(signed.get('installer') or {}).get('sha256'): errs.append('updater evidence is not bound to signed candidate artifacts')
    return {'id':'windows-release','ready':not errs,'passedTests':passed,'requiredTests':20,'errors':errs}

def block_migration(ev:Path)->dict:
    errs=[]; pp=ev/'real-migration-before-after.json'; rp=ev/'real-migration-rust-final.json'; bp=ev/'real-migration-source-binding.json'; sp=ev/'signed-candidate.json'; stages=0
    signed=read(sp) if sp.is_file() else None; signed_run=canonical_run_id((signed or {}).get('candidateRunId')); signed_exe=((signed or {}).get('exe') or {}).get('sha256')
    if signed is None or signed.get('evidenceVersion')!=3 or not signed_run or not signed_exe: errs.append('migration proof lacks valid final-root signed-candidate binding')
    for p in (pp,rp,bp):
        if not p.is_file(): errs.append(p.name+' missing')
    if pp.is_file():
        p=read(pp)
        if p.get('ok') is True and (p.get('privacy') or {}).get('rawFinancialValuesIncluded') is False: stages+=1
        else: errs.append('Python real migration proof not ok/privacy-safe')
    if rp.is_file():
        r=read(rp)
        if r.get('ok') is True and r.get('compiledRustRuntime') is True and canonical_run_id(r.get('candidateRunId'))==signed_run and r.get('candidateExeSha256')==signed_exe: stages+=1
        else: errs.append('compiled Rust real migration proof not ok or not bound to signed candidate')
    if pp.is_file() and rp.is_file():
        p=read(pp); r=read(rp); ps=p.get('source') or {}; rs=r.get('source') or {}
        if ps.get('fileSha256')!=rs.get('fileSha256'): errs.append('real migration source SHA differs between Python and Rust stages')
        if ps.get('authorityCanonicalSha256')!=rs.get('authorityCanonicalSha256'): errs.append('real migration authority hash differs between Python and Rust stages')
    if bp.is_file() and pp.is_file() and rp.is_file():
        b=read(bp); src_raw=Path(str(b.get('sourcePath') or '')); src=src_raw.resolve()
        if src_raw.is_symlink(): errs.append('real migration bound source must be a regular non-link private file')
        try:
            if src.is_file() and int(getattr(src.stat(follow_symlinks=False),'st_nlink',1) or 1)!=1: errs.append('real migration bound source must not be hardlinked')
        except OSError: errs.append('real migration bound source file identity cannot be inspected')
        try: src.relative_to(ev.resolve()); errs.append('private migration source is inside final evidence root')
        except ValueError: pass
        if b.get('evidenceVersion')!=4: errs.append('real migration binding version invalid')
        if signed is not None and (canonical_run_id(b.get('candidateRunId'))!=signed_run or b.get('signedCandidateEvidenceSha256')!=sha(sp) or b.get('candidateExeSha256')!=signed_exe): errs.append('real migration binding is not tied to this signed candidate')
        if Path(str(b.get('pythonReportPath') or '')).resolve()!=pp.resolve(): errs.append('real migration Python report path is not final-root report')
        if Path(str(b.get('rustReportPath') or '')).resolve()!=rp.resolve(): errs.append('real migration Rust report path is not final-root report')
        if not src.is_file(): errs.append('real migration bound source file missing')
        else:
            actual=sha(src)
            if b.get('sourceSha256')!=actual or int(b.get('sourceSize') or -1)!=src.stat().st_size: errs.append('real migration bound source hash/size changed')
        if b.get('pythonReportSha256')!=sha(pp) or b.get('rustReportSha256')!=sha(rp): errs.append('real migration report binding hash changed')
        ps=read(pp).get('source') or {}; rs=read(rp).get('source') or {}
        if b.get('sourceSha256')!=ps.get('fileSha256') or b.get('sourceSha256')!=rs.get('fileSha256') or b.get('authorityCanonicalSha256')!=ps.get('authorityCanonicalSha256'): errs.append('real migration binding differs from reports')
    return {'id':'real-data-migration','ready':not errs,'passedStages':stages,'requiredStages':2,'errors':errs}

def primary_blocks(ev:Path)->list[dict]:
    return [block_native(ev),block_rar(ev),block_windows(ev),block_migration(ev)]

def build_status(ev:Path)->dict:
    blocks=primary_blocks(ev); primary_ready=all(x['ready'] for x in blocks); closure_errors=verify_closure_manifest(ev)
    closure_ready=primary_ready and not closure_errors
    return {'statusVersion':2,'ready':primary_ready and closure_ready,'remainingBlockCount':sum(not x['ready'] for x in blocks),'primaryBlocksReady':primary_ready,'closureReady':closure_ready,'closureErrors':closure_errors,'blocks':blocks,'rule':'READY only when all four primary evidence blocks are coherent for the actual target candidate and the create-once final evidence manifest matches the exact root.'}

def main()->int:
    ap=argparse.ArgumentParser(); ap.add_argument('--evidence-dir',type=Path,required=True); ap.add_argument('--out',type=Path); ap.add_argument('--require-ready',action='store_true'); a=ap.parse_args()
    try: result=build_status(a.evidence_dir.resolve())
    except (OSError,ValueError,json.JSONDecodeError) as e: print('FAIL — final release evidence unreadable:',e); return 2
    text=json.dumps(result,ensure_ascii=False,indent=2)+'\n'; print(text,end='')
    if a.out:
        out=a.out.resolve(); ev=a.evidence_dir.resolve()
        try: out.relative_to(ev); inside=True
        except ValueError: inside=False
        if inside:
            print('FAIL — final release status output must not mutate the sealed evidence root')
            return 2
        out.parent.mkdir(parents=True,exist_ok=True); out.write_text(text,encoding='utf-8')
    return 1 if a.require_ready and not result['ready'] else 0
if __name__=='__main__': raise SystemExit(main())
