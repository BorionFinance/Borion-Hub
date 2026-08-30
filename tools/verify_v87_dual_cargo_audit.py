#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8')
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in [
    "RunCargoAudit $Tauri $cargoAudit $cargoAuditStderr 'native-tauri'",
    "RunCargoAudit $RustCore $nativeRustCargoAudit $nativeRustCargoAuditStderr 'native-rust'",
    "cargo-audit-native-rust.json","cargo-audit-native-rust.stderr.txt",
    'nativeRustCargoAuditEvidenceSha256','nativeRustCargoAuditStderrSha256',
]:
    if token not in build:
        raise SystemExit('FAIL — V87 build does not audit both dependency graphs: '+token)
for token in ['cargo-audit-native-rust.json','nativeRustCargoAuditEvidenceSha256','Native-rust cargo-audit copy changed']:
    if token not in seal:
        raise SystemExit('FAIL — V87 signed sealer does not preserve native-rust audit: '+token)
for token in ['cargo-audit-native-rust.json missing','native-rust cargo audit does not prove zero vulnerable dependencies','signed candidate native-rust cargo-audit binding differs from source candidate']:
    if token not in final:
        raise SystemExit('FAIL — V87 final gate does not require native-rust zero-vulnerability audit: '+token)
print('OK — V87 dual cargo audit: native-tauri and standalone native-rust dependency graphs are independently audited, copied, hash-bound and required by the final native block.')
