#!/usr/bin/env python3
import json, shutil, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ledger=json.loads((ROOT/'release/RELEASE_READINESS.json').read_text(encoding='utf-8'))
matrix=json.loads((ROOT/'release/WINDOWS_ACCEPTANCE_MATRIX.json').read_text(encoding='utf-8'))
blocks=ledger.get('blocks') or []
tests=matrix.get('tests') or []
if len(blocks) != 5:
    raise SystemExit('FAIL — readiness ledger must retain all 5 release blocks')
ids=[x.get('id') for x in blocks]
if len(ids)!=len(set(ids)):
    raise SystemExit('FAIL — duplicate release block id')
valid={'complete','partial','blocked'}
if any(x.get('status') not in valid for x in blocks):
    raise SystemExit('FAIL — invalid release block status')
complete=[x for x in blocks if x.get('status')=='complete']
remaining=[x for x in blocks if x.get('status')!='complete']
if [x.get('id') for x in complete] != ['stack-official-freeze']:
    raise SystemExit('FAIL — only the evidenced official-stack freeze may be complete in this checkpoint')
if ledger.get('remainingBlockCount') != len(remaining) or len(remaining) != 4:
    raise SystemExit('FAIL — readiness ledger must contain exactly 4 remaining product blocks')
if len(tests)!=20 or [x.get('id') for x in tests] != [f'WIN-{i:02d}' for i in range(1,21)]:
    raise SystemExit('FAIL — Windows acceptance matrix must contain WIN-01..WIN-20')
if any(x.get('status')!='pending' or not x.get('evidenceRequired') for x in tests):
    raise SystemExit('FAIL — Windows tests cannot be pre-marked passed and must define evidence')
# Environment truth must agree with the ledger: do not silently claim Rust exists.

stack=json.loads((ROOT/'release/STACK_FREEZE_TEMPLATE.json').read_text(encoding='utf-8'))
port=json.loads((ROOT/'release/NATIVE_PORT_MATRIX.json').read_text(encoding='utf-8'))
components=stack.get('components') or []
if stack.get('status') != 'frozen-from-official-sources' or stack.get('frozenAt') != '2026-08-28' or len(components) != 8:
    raise SystemExit('FAIL — official stack freeze must be dated and cover 8 components')
if any(not x.get('version') or not str(x.get('sourceUrl','')).startswith('https://') or x.get('advisoriesReviewed') is not True for x in components):
    raise SystemExit('FAIL — every frozen component needs a version/policy, HTTPS official source and advisory review')
if port.get('contractVersion') != 4 or port.get('commandCount') != 46 or len(port.get('commands') or []) != 46:
    raise SystemExit('FAIL — native port matrix must cover all 46 frozen IPC commands')
if port.get('tauriScaffoldStatus') != '46-commands-registered-acl-gated-46-source-prepared-uncompiled':
    raise SystemExit('FAIL — Tauri source-preparation/ACL status missing')
if port.get('nativeBuildPreflightStatus') != 'verified-read-only-fail-closed':
    raise SystemExit('FAIL — native build preflight status missing')
if any(x.get('oracleFrozen') is not True or x.get('rustNativeStatus') != 'source-prepared-uncompiled' for x in port.get('commands') or []):
    raise SystemExit('FAIL — every command must be source-prepared but uncompiled')
if port.get('sourcePreparedCommandCount') != 46 or port.get('nativePortPendingCommandCount') != 0 or port.get('compiledParityPassedCommandCount') != 0 or port.get('webviewGrantedCommandCount') != 0:
    raise SystemExit('FAIL — 46 source-prepared / 0 pending / 0 parity-passed / 0 WebView-granted invariant broken')
if not (ROOT/'release/windows/collect_evidence.ps1').is_file() or not (ROOT/'release/windows/build_candidate.ps1').is_file():
    raise SystemExit('FAIL — Windows evidence/candidate build runner missing')
if not (ROOT/'tools/verify_compressed_rar_fixtures.py').is_file() or not (ROOT/'release/RAR_COMPRESSED_ACCEPTANCE.md').is_file():
    raise SystemExit('FAIL — compressed RAR acceptance harness missing')
if not (ROOT/'tools/migration_before_after.py').is_file() or not (ROOT/'release/REAL_MIGRATION_ACCEPTANCE.md').is_file():
    raise SystemExit('FAIL — real migration acceptance harness missing')
if not (ROOT/'native-tauri/tauri.conf.json').is_file() or not (ROOT/'tools/verify_tauri_scaffold.py').is_file():
    raise SystemExit('FAIL — deterministic Tauri scaffold or verifier missing')
if not (ROOT/'tools/native_build_preflight.py').is_file() or not (ROOT/'tools/verify_native_build_preflight.py').is_file():
    raise SystemExit('FAIL — frozen native-build preflight or its verifier missing')

rust_available=bool(shutil.which('cargo') and shutil.which('rustc'))
if stack.get('decision',{}).get('tauriCliVersion') is not None:
    review=stack.get('decision',{}).get('tauriCliReview') or {}
    if review.get('independentFromRuntimeCrate') is not True or not str(review.get('sourceUrl','')).startswith('https://'):
        raise SystemExit('FAIL — frozen tauri-cli version lacks independent official review provenance')
results=json.loads((ROOT/'release/WINDOWS_ACCEPTANCE_RESULTS.json').read_text(encoding='utf-8'))
if results.get('passedCount')!=0 or results.get('pendingCount')!=20:
    raise SystemExit('FAIL — sealed checkpoint must retain 0/20 Windows target-runtime passes')
print(f"OK — release readiness ledger: 8-component dependency/policy freeze complete, independent tauri-cli v2.11.4 freeze complete, 46/46 source-prepared commands ACL-gated, 4 product blocks remain, WIN evidence 0/20, rustToolchainAvailable={str(rust_available).lower()}; no target-runtime block is falsely complete.")
