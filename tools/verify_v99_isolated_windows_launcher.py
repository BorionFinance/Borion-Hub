#!/usr/bin/env python3
"""Verify that the Windows launcher uses and removes an isolated temp venv."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTROLLER = ROOT / "WINDOWS_VERIFY_ISOLATED.py"


def main() -> int:
    text = CONTROLLER.read_text(encoding="utf-8")
    required = [
        'tempfile.TemporaryDirectory(prefix="borion-desktop-verify-")',
        '[sys.executable, "-m", "venv", str(venv)]',
        '[str(python), str(PREPARE), "--install"]',
        '[str(python), str(PREPARE), "--verify"]',
    ]
    missing = [marker for marker in required if marker not in text]
    if missing:
        raise SystemExit(f"FAIL — isolated Windows launcher invariant missing: {missing}")
    if "rmtree(" in text or "shell=True" in text:
        raise SystemExit("FAIL — isolated controller must rely on tempfile cleanup without shell deletion")
    print("OK — V99 Windows verification uses a unique tempfile-managed venv without modifying the user Python.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
