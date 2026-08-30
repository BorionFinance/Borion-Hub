#!/usr/bin/env python3
"""Verify the Windows lock launcher only selects Python and delegates."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "PREPARAR_LOCKS_WINDOWS.cmd").read_text(encoding="utf-8")


def main() -> int:
    required = ["@echo off", 'cd /d "%~dp0"', "py -3 WINDOWS_PREPARE_LOCKS.py", "python WINDOWS_PREPARE_LOCKS.py", "exit /b %errorlevel%"]
    missing = [token for token in required if token not in TEXT]
    if missing:
        raise SystemExit(f"FAIL — V110 thin lock launcher invariant missing: {missing}")
    forbidden = ["cargo ", "powershell", "del ", "rmdir ", "curl ", "http://", "https://"]
    present = [token for token in forbidden if token.lower() in TEXT.lower()]
    if present:
        raise SystemExit(f"FAIL — V110 launcher bypasses the controller: {present}")
    print("OK — V110 Windows lock launcher only selects Python, delegates to the tested controller and propagates failures.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
