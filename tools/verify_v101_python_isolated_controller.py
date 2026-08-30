#!/usr/bin/env python3
"""Source gate for the cross-platform isolated verification controller."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTROLLER = ROOT / "WINDOWS_VERIFY_ISOLATED.py"


def main() -> int:
    text = CONTROLLER.read_text(encoding="utf-8")
    required = [
        'ROOT = Path(__file__).resolve().parent',
        'tempfile.TemporaryDirectory(prefix="borion-desktop-verify-")',
        '[sys.executable, "-m", "venv", str(venv)]',
        '[str(python), str(PREPARE), "--install"]',
        '[str(python), str(PREPARE), "--verify"]',
        'importlib.metadata.version(\'rarfile\') == \'4.5\'',
    ]
    missing = [marker for marker in required if marker not in text]
    if missing:
        raise SystemExit(f"FAIL — V101 isolated controller invariant missing: {missing}")
    forbidden = ["shell=True", "os.system(", "eval(", "exec(", "rmtree("]
    present = [marker for marker in forbidden if marker in text]
    if present:
        raise SystemExit(f"FAIL — V101 isolated controller unsafe primitive present: {present}")
    print("OK — V101 isolated verification controller uses tempfile cleanup, local preparation and no shell execution.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
