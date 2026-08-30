#!/usr/bin/env python3
from __future__ import annotations
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
runtime=(ROOT/'native-tauri/src/runtime.rs').read_text(encoding='utf-8')
template=(ROOT/'tools/native_tauri_runtime.rs').read_text(encoding='utf-8')
preflight=(ROOT/'tools/native_build_preflight.py').read_text(encoding='utf-8')
freeze=json.loads((ROOT/'release/STACK_FREEZE_TEMPLATE.json').read_text(encoding='utf-8'))
need='if canonical_json(&data)!=payload_row.0{return Err(integrity("Deleted profile backup payload is not canonical JSON"));}'
if need not in runtime or need not in template:
    raise SystemExit('FAIL — deleted-profile restore canonical payload parity guard missing')
cli=freeze.get('decision',{}).get('tauriCliVersion')
if cli is not None:
    review=freeze.get('decision',{}).get('tauriCliReview') or {}
    if review.get('independentFromRuntimeCrate') is not True or not str(review.get('sourceUrl','')).startswith('https://'):
        raise SystemExit('FAIL — later independent Tauri CLI freeze lacks review provenance')
policy=str(freeze.get('decision',{}).get('tauriCliVersionPolicy') or '')
if 'Independent from tauri crate' not in policy:
    raise SystemExit('FAIL — independent Tauri CLI freeze policy missing')
if 'TAURI_CLI_VERSION_UNFROZEN' not in preflight:
    raise SystemExit('FAIL — preflight does not fail closed while CLI version is unfrozen')
if 'elif tauri_cli_version != expected_tauri_cli:' not in preflight:
    raise SystemExit('FAIL — preflight does not compare CLI against its independent frozen version')
print('OK — V18 hardening: canonical deleted-profile restore parity + independent fail-closed Tauri CLI freeze policy.')
