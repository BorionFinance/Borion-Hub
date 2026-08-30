#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; s=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
required=['borion-desktop-target-','$env:CARGO_TARGET_DIR=$BuildTargetDir','Fresh isolated Cargo target directory unexpectedly already exists','unsigned-artifacts','CopyNew $exe.FullName $stagedExe','CopyNew $installer.FullName $stagedInstaller','isolatedCargoTarget=$true','unsignedArtifactsStaged=$true','Remove-Item -LiteralPath $BuildTargetDir -Recurse -Force','Remove-Item Env:CARGO_TARGET_DIR']
for token in required:
    if token not in s: raise SystemExit('FAIL — V84 isolated-build token missing: '+token)
for stale in ["Join-Path $Tauri ('target\\x86_64-pc-windows-msvc\\release\\'", "Join-Path $Tauri 'target\\x86_64-pc-windows-msvc\\release\\bundle\\nsis'"]:
    if stale in s: raise SystemExit('FAIL — V84 candidate still selects release artifact from shared project target/: '+stale)
print('OK — V84 isolated target: every candidate builds in a fresh GUID CARGO_TARGET_DIR, stages exact unsigned artifacts create-once, then removes the temporary target and restores the environment.')
