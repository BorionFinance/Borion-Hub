#!/usr/bin/env python3
"""V131: hash-bind the MSVC linker and Windows SDK resource/manifest tools."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
pre=(ROOT/'tools/native_build_preflight.py').read_text(encoding='utf-8'); locks=(ROOT.parent/'WINDOWS_PREPARE_LOCKS.py').read_text(encoding='utf-8'); build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8'); seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8'); final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for name in ('link','rc','mt'):
 if f'"{name}"' not in pre: raise SystemExit('FAIL — V131 preflight tool missing: '+name)
 if f'"{name}": ((tools.get("{name}")' not in locks: raise SystemExit('FAIL — V131 lock fingerprint missing: '+name)
 if f"Assert-ToolExecutableIdentity '{name}' '{name}'" not in build: raise SystemExit('FAIL — V131 candidate identity check missing: '+name)
 if f"{name}=[ordered]@" not in build: raise SystemExit('FAIL — V131 candidate evidence missing: '+name)
 if f"toolchainExecutables.{name}.sha256" not in seal: raise SystemExit('FAIL — V131 signed sealer identity missing: '+name)
 if f"'{name}':{{'path':(tools.get('{name}')" not in final: raise SystemExit('FAIL — V131 final identity binding missing: '+name)
print('OK — V131 Windows SDK/MSVC provenance: cl.exe plus link.exe, rc.exe and mt.exe are path/SHA-256 bound through lock preparation, candidate and signed/final evidence.')
