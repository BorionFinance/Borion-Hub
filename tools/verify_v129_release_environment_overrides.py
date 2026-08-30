#!/usr/bin/env python3
"""V129: reject build-semantic Cargo/Rust/Python/native compiler environment injection."""
from __future__ import annotations
import importlib.util
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('rep',ROOT/'tools/release_environment_policy.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
cases={
 'RUSTC':'evil-rustc','RUSTC_BOOTSTRAP':'1','PYTHONPATH':'C:/inject','CARGO_REGISTRIES_EVIL_INDEX':'https://example.invalid',
 'CARGO_SOURCE_CRATES_IO_REPLACE_WITH':'evil','CARGO_NET_OFFLINE':'true','CC':'evil-cl','CL':'/DATTACK','_CL_':'/link evil','LINK':'/INCREMENTAL',
 'CFLAGS_X86_64_PC_WINDOWS_MSVC':'-DATTACK','TARGET_CC':'evil-cc',
}
for name,value in cases.items():
 found=m.forbidden_overrides({'PATH':'x',name:value})
 if name not in found: raise SystemExit('FAIL — V129 accepted dangerous environment override: '+name)
allowed=m.forbidden_overrides({'PATH':'x','CARGO_TARGET_DIR':'C:/isolated','INCLUDE':'C:/sdk/include','LIB':'C:/sdk/lib','LIBPATH':'C:/sdk/lib'})
if allowed: raise SystemExit('FAIL — V129 rejected required isolated-target/MSVC environment: '+repr(allowed))
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8'); final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for token in ['release_environment_policy.py','--require-clean','Release environment/config policy failed during']:
 if token not in build: raise SystemExit('FAIL — V129 candidate shared environment policy token missing: '+token)
if 'candidate release environment/config policy differs from frozen same-run preflight' not in final: raise SystemExit('FAIL — V129 final policy binding missing')
print('OK — V129 release environment: Cargo/Rust/Python/native compiler injection is fail-closed while required MSVC INCLUDE/LIB and isolated CARGO_TARGET_DIR remain allowed.')
