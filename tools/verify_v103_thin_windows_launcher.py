#!/usr/bin/env python3
"""Verify the Windows wrapper delegates all temp lifecycle to tested Python."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "PREPARAR_E_VERIFICAR_WINDOWS.cmd"


def main() -> int:
    text = LAUNCHER.read_text(encoding="utf-8")
    required = [
        'cd /d "%~dp0"',
        "py -3 WINDOWS_VERIFY_ISOLATED.py",
        "python WINDOWS_VERIFY_ISOLATED.py",
        "exit /b %errorlevel%",
    ]
    missing = [marker for marker in required if marker not in text]
    if missing:
        raise SystemExit(f"FAIL — V103 thin Windows launcher invariant missing: {missing}")
    forbidden = ["rmdir ", "del ", "venv ", "%TEMP%", "%RANDOM%", "powershell", "curl ", "http://", "https://"]
    present = [marker for marker in forbidden if marker.lower() in text.lower()]
    if present:
        raise SystemExit(f"FAIL — V103 launcher retained fragile lifecycle/network logic: {present}")
    print("OK — V103 Windows launcher only selects Python, delegates to the tested controller and propagates failures.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
