#!/usr/bin/env python3
"""Forbid convenience flags that bypass frozen release prerequisites."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "GERAR_CANDIDATO_WINDOWS.cmd").read_text(encoding="utf-8")


def main() -> int:
    forbidden = [
        "-BootstrapLock",
        "-ExecutionPolicy",
        "Bypass",
        "cmd /c",
        "start ",
        "curl ",
        "wget ",
        "http://",
        "https://",
        "|| exit /b 0",
    ]
    present = [marker for marker in forbidden if marker.lower() in TEXT.lower()]
    if present:
        raise SystemExit(f"FAIL — V106 candidate launcher contains bypass/network primitive: {present}")
    print("OK — V106 candidate launcher cannot bootstrap locks, bypass policy, hide failures or fetch network content.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
