#!/usr/bin/env python3
"""Source gate for the simple Windows checkpoint validation launcher."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "PREPARAR_E_VERIFICAR_WINDOWS.cmd"


def main() -> int:
    text = LAUNCHER.read_text(encoding="utf-8")
    required = [
        "@echo off",
        "setlocal",
        'cd /d "%~dp0"',
        "where py >nul 2>&1",
        "py -3 WINDOWS_VERIFY_ISOLATED.py",
        "python WINDOWS_VERIFY_ISOLATED.py",
        "exit /b %errorlevel%",
    ]
    missing = [marker for marker in required if marker not in text]
    if missing:
        raise SystemExit(f"FAIL — Windows launcher invariant missing: {missing}")
    forbidden = ["powershell -Command", "curl ", "wget ", "http://", "https://", "start ", "rmdir ", "del "]
    present = [marker for marker in forbidden if marker.lower() in text.lower()]
    if present:
        raise SystemExit(f"FAIL — Windows launcher contains network/shell expansion primitive: {present}")
    print("OK — V98 Windows launcher stays in the checkpoint directory and propagates verification failures.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
