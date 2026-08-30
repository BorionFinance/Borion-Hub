#!/usr/bin/env python3
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
script_path = ROOT / 'release/windows/build_candidate.ps1'
text = script_path.read_text(encoding='utf-8')
errors=[]

def need(needle,label):
    if needle not in text: errors.append(f'missing {label}: {needle}')
def forbid(needle,label):
    if needle in text: errors.append(f'forbidden {label}: {needle}')

need("$IsWindowsHost = ($env:OS -eq 'Windows_NT')", 'PowerShell 5.1-compatible Windows detection')
need("if (-not $IsWindowsHost) { throw 'Borion candidate build is Windows-only.' }", 'Windows-only fail-closed guard')
forbid('$IsWindows)', 'PowerShell-Core-only Windows automatic variable')
need('Run PREPARAR_LOCKS_WINDOWS.cmd, review both printed hashes', 'explicit reviewed Cargo.lock handoff')
forbid('generate-lockfile', 'candidate build must not generate dependency locks')
forbid('BootstrapLock', 'candidate build lock bootstrap bypass')
need('--json --require-ready', 'frozen-stack preflight enforcement')
need("$CargoExe test --manifest-path (Join-Path $RustCore 'Cargo.toml') --locked", 'native core locked tests through frozen Cargo executable')
need("run_compiled_command_smoke.ps1", 'Tauri locked Windows test + 46-command evidence runner')
need("$CargoExe check --manifest-path (Join-Path $Tauri 'Cargo.toml') --locked --target x86_64-pc-windows-msvc", 'Tauri locked Windows check through frozen Cargo executable')
need('Push-Location $Tauri', 'Tauri CLI project-directory execution')
need('$CargoExe tauri build --bundles nsis --target x86_64-pc-windows-msvc', 'documented Tauri NSIS target build through frozen Cargo executable')
need('Pop-Location', 'working-directory restoration')
forbid('$CargoExe tauri build --manifest-path', 'unsupported/fragile Tauri CLI manifest-path invocation')
need("if ($lockBefore -ne $lockAfter) { throw 'native-tauri/Cargo.lock changed during locked build.' }", 'native-tauri Cargo.lock immutability proof')
need("if ($coreLockBefore -ne $coreLockAfter) { throw 'native-rust/Cargo.lock changed during locked build.' }", 'native-rust Cargo.lock immutability proof')
need('compiledCommandSmokeEvidence=$compiledSmokeEvidence', 'candidate report compiled-command evidence link')
need('Get-AuthenticodeSignature', 'Authenticode evidence')
need("status='candidate-not-release'", 'candidate cannot self-promote to release')
need('WIN-01..WIN-20', 'release evidence reminder')
if errors:
    print('FAIL — Windows candidate pipeline source gate')
    for e in errors: print(' -',e)
    raise SystemExit(1)
print('OK — Windows candidate pipeline source gate: frozen-stack preflight, exact Cargo executable, dual locked Cargo graphs, isolated project-directory Tauri NSIS build, lock immutability, Authenticode evidence and candidate-not-release semantics are enforced.')
