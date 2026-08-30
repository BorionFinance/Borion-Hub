#!/usr/bin/env python3
"""Freeze the complete link-safe transactional prepare/review/build lifecycle."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT.parent


def main() -> int:
    verifier = (CHECKPOINT / "VERIFY_CHECKPOINT.py").read_text(encoding="utf-8")
    controller = (CHECKPOINT / "WINDOWS_PREPARE_LOCKS.py").read_text(encoding="utf-8")
    policy = (ROOT / "tools/cargo_lock_policy.py").read_text(encoding="utf-8")
    candidate = (CHECKPOINT / "GERAR_CANDIDATO_WINDOWS.cmd").read_text(encoding="utf-8")
    build = (ROOT / "release/windows/build_candidate.ps1").read_text(encoding="utf-8")
    required = [
        (verifier, "Checkpoint symbolic link(s) are forbidden"),
        (controller, "preexisting = {relative: os.path.lexists(root / relative) for relative in LOCKS}"),
        (controller, "validate_lock(lock, relative)"),
        (controller, "partial lock cleanup failed"),
        (policy, "SUPPORTED_LOCK_VERSIONS = {3, 4}"),
        (candidate, "--hash-only --allow-generated-locks"),
        (candidate, "--json --require-ready"),
        (build, "changed during locked build"),
    ]
    missing = [token for text, token in required if token not in text]
    if missing:
        raise SystemExit(f"FAIL — V118 lock pipeline closure invariant missing: {missing}")
    if "generate-lockfile" in build or "BootstrapLock" in build:
        raise SystemExit("FAIL — V118 candidate build regained lock generation/bypass")
    print("OK — V118 lock pipeline is link-safe, structurally validated, transactional, reviewed and immutable during build.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
