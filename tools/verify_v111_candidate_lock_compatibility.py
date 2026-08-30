#!/usr/bin/env python3
"""Require candidate integrity to accept only reviewed generated locks."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "GERAR_CANDIDATO_WINDOWS.cmd").read_text(encoding="utf-8")


def main() -> int:
    integrity = '"%BORION_PYTHON%" VERIFY_CHECKPOINT.py --hash-only --allow-generated-locks'
    if TEXT.count(integrity) != 1:
        raise SystemExit("FAIL — V111 selected candidate Python must use the exact generated-lock integrity mode")
    if TEXT.count("native_build_preflight.py --json --require-ready") != 1:
        raise SystemExit("FAIL — V111 candidate launcher no longer requires both generated locks/readiness")
    if "WINDOWS_PREPARE_LOCKS.py" in TEXT or "generate-lockfile" in TEXT or "-BootstrapLock" in TEXT:
        raise SystemExit("FAIL — V111 candidate launcher silently bootstraps locks")
    print("OK — V111 candidate integrity accepts the exact reviewed locks while readiness still blocks missing locks and silent bootstrap.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
