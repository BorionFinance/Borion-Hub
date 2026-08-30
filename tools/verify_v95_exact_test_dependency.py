#!/usr/bin/env python3
"""Require the exact rarfile version proven by this checkpoint."""
from __future__ import annotations

import importlib.metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    requirements = [
        line.strip()
        for line in (ROOT / "requirements-test.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if requirements != ["rarfile==4.5"]:
        raise SystemExit("FAIL — V95 requires the exact tested dependency rarfile==4.5")
    try:
        installed = importlib.metadata.version("rarfile")
    except importlib.metadata.PackageNotFoundError as exc:
        raise SystemExit("FAIL — rarfile 4.5 is not installed") from exc
    if installed != "4.5":
        raise SystemExit(f"FAIL — expected rarfile 4.5, found {installed}")
    print("OK — V95 exact local test dependency is pinned and installed as rarfile 4.5.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
