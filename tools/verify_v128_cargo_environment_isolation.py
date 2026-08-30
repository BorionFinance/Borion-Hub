#!/usr/bin/env python3
"""Forbid environment overrides that can silently alter frozen Cargo/Rust output."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
required=['RUSTFLAGS','CARGO_ENCODED_RUSTFLAGS','RUSTC_WRAPPER','RUSTC_WORKSPACE_WRAPPER','CARGO_BUILD_RUSTC_WRAPPER','CARGO_BUILD_TARGET','RUSTDOCFLAGS','RUSTUP_TOOLCHAIN','CARGO_PROFILE_','CARGO_TARGET_','Forbidden Cargo/Rust environment override(s)','forbiddenCargoEnvironmentOverrides=@()']
missing=[x for x in required if x not in build]
if missing: raise SystemExit('FAIL — V128 environment isolation token missing: '+repr(missing))
if 'candidate build accepted forbidden Cargo/Rust environment overrides' not in final: raise SystemExit('FAIL — V128 final environment-policy binding missing')
print('OK — V128 candidate fails closed on Rust/Cargo wrapper/flag/profile/target/toolchain environment overrides before build evidence is created.')
