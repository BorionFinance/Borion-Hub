#!/usr/bin/env python3
"""Verify the guarded Windows candidate-build entry point is complete."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "GERAR_CANDIDATO_WINDOWS.cmd"


def main() -> int:
    text = LAUNCHER.read_text(encoding="utf-8")
    required = [
        'set "BORION_PYTHON="',
        'py -3 -c "import sys; print(sys.executable)"',
        'python -c "import sys; print(sys.executable)"',
        '"%BORION_PYTHON%" VERIFY_CHECKPOINT.py --hash-only',
        '"%BORION_PYTHON%" desktop-prototype\\tools\\native_build_preflight.py --json --require-ready',
        "where powershell.exe >nul 2>&1",
        'powershell.exe -NoLogo -NoProfile -NonInteractive -File "desktop-prototype\\release\\windows\\build_candidate.ps1" -PythonExe "%BORION_PYTHON%"',
        "exit /b %errorlevel%",
    ]
    missing = [marker for marker in required if marker not in text]
    if missing:
        raise SystemExit(f"FAIL — V104 candidate launcher invariant missing: {missing}")
    print("OK — V104 Windows candidate launcher includes checkpoint integrity, fail-closed preflight and guarded PowerShell build entry.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
