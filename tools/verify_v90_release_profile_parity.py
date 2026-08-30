#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SMOKE=ROOT/'release/windows/run_compiled_command_smoke.ps1'
ALLOWED={
 ('native-tauri/src/main.rs','#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]'),
 ('native-tauri/src/lib.rs','#[cfg(test)]'),
 ('native-tauri/src/runtime.rs','#[cfg(test)]'),
 ('native-tauri/src/backup.rs','#[cfg(test)]'),
}
def fail(msg): raise SystemExit('FAIL — '+msg)
def main():
 s=SMOKE.read_text(encoding='utf-8')
 tok="@('test','--release','--locked','--target','x86_64-pc-windows-msvc','--','--nocapture')"
 if tok not in s: fail('compiled command smoke is not exact locked Windows release-profile cargo test')
 seen=set()
 for base in (ROOT/'native-tauri/src',ROOT/'native-rust/src'):
  for p in sorted(base.rglob('*.rs')):
   rel=p.relative_to(ROOT).as_posix()
   for line in p.read_text(encoding='utf-8').splitlines():
    t=line.strip()
    if '[cfg(' in t or '[cfg_attr(' in t:
     item=(rel,t); seen.add(item)
     if item not in ALLOWED: fail(f'unapproved conditional compilation can drift release behavior: {rel}: {t}')
 if seen!=ALLOWED:
  missing=sorted(ALLOWED-seen); fail('approved cfg inventory drifted: '+repr(missing))
 print('OK — V90 release-profile parity: compiled contract smoke runs optimized --release on the locked Windows target and Rust conditional-compilation inventory is frozen.')
if __name__=='__main__': main()
