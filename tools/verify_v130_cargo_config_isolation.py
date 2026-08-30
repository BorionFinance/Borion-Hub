#!/usr/bin/env python3
"""V130: hidden Cargo config hierarchy cannot alter lock generation or candidate build."""
from __future__ import annotations
import importlib.util,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('rep',ROOT/'tools/release_environment_policy.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='borion-v130-') as td:
 base=Path(td); root=base/'repo'; work=root/'native-tauri'; work.mkdir(parents=True); home=base/'home'; home.mkdir()
 clean=m.inspect_policy(root,[root,work],{'PATH':'x','HOME':str(home)})
 if not clean['clean'] or clean['cargoConfigurationFiles']: raise SystemExit('FAIL — V130 clean fixture rejected')
 cfg=root/'.cargo/config.toml'; cfg.parent.mkdir(); cfg.write_text('[build]\nrustflags=["-C","target-cpu=native"]\n')
 dirty=m.inspect_policy(root,[root,work],{'PATH':'x','HOME':str(home)})
 if dirty['clean'] or not any(str(cfg.resolve())==x for x in dirty['cargoConfigurationFiles']): raise SystemExit('FAIL — V130 project Cargo config injection not detected')
 cfg.unlink(); hc=home/'.cargo/config'; hc.parent.mkdir(); hc.write_text('[net]\noffline=true\n')
 dirty=m.inspect_policy(root,[root,work],{'PATH':'x','HOME':str(home)})
 if dirty['clean'] or not any(str(hc.resolve())==x for x in dirty['cargoConfigurationFiles']): raise SystemExit('FAIL — V130 Cargo-home config injection not detected')
pre=(ROOT/'tools/native_build_preflight.py').read_text(encoding='utf-8'); locks=(ROOT.parent/'WINDOWS_PREPARE_LOCKS.py').read_text(encoding='utf-8'); build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
for token in ['CARGO_CONFIG_OVERRIDE_PRESENT','releaseEnvironmentPolicy']:
 if token not in pre: raise SystemExit('FAIL — V130 preflight Cargo-config token missing: '+token)
if 'release-environment-policy' not in locks: raise SystemExit('FAIL — V130 lock preparation does not bind environment/config policy')
if "Assert-ReleaseEnvironmentPolicy 'post-NSIS'" not in build: raise SystemExit('FAIL — V130 candidate does not recheck Cargo config after build')
print('OK — V130 Cargo config isolation: project/ancestor/Cargo-home config files fail closed for lock preparation, preflight and candidate continuity.')
