#!/usr/bin/env python3
"""Source gate for the read-only Windows native readiness launcher."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "VERIFICAR_PRONTIDAO_WINDOWS.cmd"


def main() -> int:
    text = LAUNCHER.read_text(encoding="utf-8")
    required = [
        "@echo off",
        'cd /d "%~dp0"',
        "py -3 desktop-prototype\\tools\\native_build_preflight.py --json --require-ready",
        "python desktop-prototype\\tools\\native_build_preflight.py --json --require-ready",
        "exit /b %errorlevel%",
    ]
    missing = [marker for marker in required if marker not in text]
    if missing:
        raise SystemExit(f"FAIL — Windows readiness launcher invariant missing: {missing}")
    forbidden = ["build_candidate", "cargo ", "rmdir ", "del ", "curl ", "http://", "https://"]
    present = [marker for marker in forbidden if marker.lower() in text.lower()]
    if present:
        raise SystemExit(f"FAIL — Windows readiness launcher must remain read-only: {present}")
    print("OK — V100 Windows readiness launcher only runs the fail-closed native preflight and propagates blockers.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
