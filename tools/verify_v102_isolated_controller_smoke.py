#!/usr/bin/env python3
"""Behaviorally prove isolated offline preparation and automatic cleanup."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTROLLER = ROOT / "WINDOWS_VERIFY_ISOLATED.py"


def main() -> int:
    temp_root = Path(tempfile.gettempdir())
    before = {path.name for path in temp_root.glob("borion-desktop-verify-*")}
    completed = subprocess.run(
        [sys.executable, str(CONTROLLER), "--smoke"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )
    after = {path.name for path in temp_root.glob("borion-desktop-verify-*")}
    leaked = sorted(after - before)
    if completed.returncode != 0 or "SMOKE_OK" not in completed.stdout:
        raise SystemExit("FAIL — V102 isolated controller smoke failed:\n" + completed.stdout + completed.stderr)
    if leaked:
        raise SystemExit(f"FAIL — V102 isolated controller leaked temp directories: {leaked}")
    print("OK — V102 isolated controller installs offline, verifies hashes and removes its temporary environment.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
