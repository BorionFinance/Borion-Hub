#!/usr/bin/env python3
"""Verify the explicit Python dependency contract required by local gates."""
from __future__ import annotations

import importlib.metadata
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQ = ROOT / "requirements-test.txt"


def version_tuple(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d+)\.(\d+)(?:\.\d+)?(?:[+.-].*)?", value)
    if not match:
        raise SystemExit(f"FAIL — unsupported rarfile version format: {value!r}")
    return int(match.group(1)), int(match.group(2))


def main() -> int:
    expected = "rarfile==4.5"
    lines = [
        line.strip()
        for line in REQ.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if lines != [expected]:
        raise SystemExit(f"FAIL — requirements-test.txt must contain exactly {expected!r}")

    try:
        installed = importlib.metadata.version("rarfile")
    except importlib.metadata.PackageNotFoundError as exc:
        raise SystemExit(
            "FAIL — rarfile is missing; run: python PREPARE_AND_VERIFY.py --install"
        ) from exc
    major, minor = version_tuple(installed)
    if (major, minor) != (4, 5):
        raise SystemExit(f"FAIL — rarfile {installed} does not match the tested version 4.5")

    print(f"OK — V93 explicit test dependency contract: rarfile {installed} is installed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
