#!/usr/bin/env python3
from pathlib import Path
import json
ROOT=Path(__file__).resolve().parents[1]
freeze=json.loads((ROOT/'release/STACK_FREEZE_TEMPLATE.json').read_text(encoding='utf-8'))
prov=json.loads((ROOT/'release/TAURI_CLI_FREEZE_PROVENANCE.json').read_text(encoding='utf-8'))
dec=freeze.get('decision') or {}
assert dec.get('tauriCliVersion')=='2.11.4', dec.get('tauriCliVersion')
review=dec.get('tauriCliReview') or {}
assert review.get('independentFromRuntimeCrate') is True
assert review.get('sourceUrl')=='https://github.com/tauri-apps/tauri/releases/tag/tauri-cli-v2.11.4'
assert prov.get('releaseTag')=='tauri-cli-v2.11.4'
assert prov.get('publishedAt')=='2026-06-28T17:02:17Z'
a=prov.get('windowsAsset') or {}
assert a.get('name')=='cargo-tauri-x86_64-pc-windows-msvc.zip'
assert a.get('size')==7399306
assert a.get('sha256')=='0743e30a661a35d63339b24cf63828f97ba5389a1d7f13b368a542794dd0a3f3'
pre=(ROOT/'tools/native_build_preflight.py').read_text(encoding='utf-8')
assert 'TAURI_CLI_VERSION_UNFROZEN' in pre and 'TAURI_CLI_VERSION_MISMATCH' in pre
verify=(ROOT/'tools/verify_native_build_preflight.py').read_text(encoding='utf-8')
assert '2.11.4' in verify and 'TAURI_CLI_VERSION_MISMATCH' in verify
print('OK — V29 Tauri CLI freeze: cargo-tauri 2.11.4 is independently frozen with official release/Windows-asset provenance and exact-version preflight enforcement.')
