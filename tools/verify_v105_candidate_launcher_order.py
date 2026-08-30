#!/usr/bin/env python3
"""Require hash verification and readiness preflight before any build call."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "GERAR_CANDIDATO_WINDOWS.cmd").read_text(encoding="utf-8")


def main() -> int:
    build = TEXT.index("powershell.exe -NoLogo -NoProfile -NonInteractive -File")
    python_ready = TEXT.index(":python_ready")
    integrity = TEXT.index('"%BORION_PYTHON%" VERIFY_CHECKPOINT.py --hash-only --allow-generated-locks')
    preflight = TEXT.index('"%BORION_PYTHON%" desktop-prototype\\tools\\native_build_preflight.py --json --require-ready')
    if not (python_ready < integrity < preflight < build):
        raise SystemExit("FAIL — V105 selected Python, integrity and preflight must precede candidate build")
    if TEXT.count("if errorlevel 1 exit /b %errorlevel%") < 2:
        raise SystemExit("FAIL — V105 integrity/preflight must fail closed")
    print("OK — V105 one selected Python runs integrity + preflight before the guarded candidate build starts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
