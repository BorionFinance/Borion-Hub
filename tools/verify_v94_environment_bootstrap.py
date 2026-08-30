#!/usr/bin/env python3
"""Behavioral gate for the safe one-command local environment bootstrap."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = ROOT / "PREPARE_AND_VERIFY.py"


def main() -> int:
    source = BOOTSTRAP.read_text(encoding="utf-8")
    required = [
        'ROOT = Path(__file__).resolve().parent',
        '"-m"',
        '"pip"',
        '"install"',
        '"--disable-pip-version-check"',
        '"--no-index"',
        '"--find-links"',
        'str(VENDOR)',
        'str(REQ)',
        'subprocess.run([sys.executable, str(VERIFIER)]',
    ]
    missing = [marker for marker in required if marker not in source]
    if missing:
        raise SystemExit(f"FAIL — V94 bootstrap invariant missing: {missing}")
    forbidden = ["shell=True", "os.system(", "eval(", "exec("]
    present = [marker for marker in forbidden if marker in source]
    if present:
        raise SystemExit(f"FAIL — V94 bootstrap unsafe primitive present: {present}")

    completed = subprocess.run(
        [sys.executable, str(BOOTSTRAP)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if completed.returncode != 0 or "local prerequisites" not in completed.stdout:
        raise SystemExit(
            "FAIL — V94 bootstrap prerequisite check failed:\n"
            + completed.stdout
            + completed.stderr
        )
    print("OK — V94 one-command bootstrap is path-safe, shell-free and behaviorally verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
