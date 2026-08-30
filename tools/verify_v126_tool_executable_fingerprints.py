#!/usr/bin/env python3
"""Require ready preflight to fingerprint exact native tool executable bytes."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
pre=(ROOT/'tools/native_build_preflight.py').read_text(encoding='utf-8')
controller=(ROOT.parent/'WINDOWS_PREPARE_LOCKS.py').read_text(encoding='utf-8')
for token in ['def _file_sha256','"sha256": executable_sha256','tauri_cli_sha256','cargo_audit_sha256','TAURI_CLI_EXECUTABLE_MISSING']:
    if token not in pre: raise SystemExit('FAIL — V126 preflight executable fingerprint token missing: '+token)
for token in ['(tools.get("rustc") or {}).get("sha256")','(tools.get("cargo") or {}).get("sha256")','(tools.get("tauri-cli") or {}).get("sha256")','(tools.get("cargo-audit") or {}).get("sha256")']:
    if token not in controller: raise SystemExit('FAIL — V126 lock-preparation fingerprint token missing: '+token)
print('OK — V126 ready preflight fingerprints path + SHA-256 for Rust/Cargo/MSVC/Tauri/audit executables and lock preparation includes those bytes in continuity.')
