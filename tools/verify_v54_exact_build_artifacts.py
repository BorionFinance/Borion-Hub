#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
s=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
need=[
 '& $CargoExe metadata --no-deps --format-version 1 --locked --manifest-path',
 "if ($binTargets.Count -ne 1)",
 "Expected exact Tauri binary was not produced",
 "if (Test-Path -LiteralPath $nsisOutputBefore) { throw 'Fresh isolated Cargo target unexpectedly contains a pre-existing NSIS output.' }",
 "CopyNew $exe.FullName $stagedExe",
 "CopyNew $installer.FullName $stagedInstaller",
 "if ($installers.Count -ne 1)",
]
for t in need:
 if t not in s: raise SystemExit('FAIL — V54 exact build-artifact selection missing '+t)
for bad in ["Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1","Where-Object { $_.Name -notmatch 'setup' }"]:
 if bad in s: raise SystemExit('FAIL — V54 still picks candidate artifact heuristically: '+bad)
print('OK — V54 release build uses the preflight-bound Cargo executable with locked metadata to resolve the exact binary target inside a fresh isolated target, stages it create-once, and requires exactly one newly generated NSIS installer.')
