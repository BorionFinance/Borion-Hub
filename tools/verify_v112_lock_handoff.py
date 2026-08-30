#!/usr/bin/env python3
"""Verify the prepare-review-build handoff remains explicit and locked."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT.parent


def main() -> int:
    controller = (CHECKPOINT / "WINDOWS_PREPARE_LOCKS.py").read_text(encoding="utf-8")
    candidate = (CHECKPOINT / "GERAR_CANDIDATO_WINDOWS.cmd").read_text(encoding="utf-8")
    build = (ROOT / "release/windows/build_candidate.ps1").read_text(encoding="utf-8")
    baseline = (ROOT / "tools/verify_release_source_baseline.py").read_text(encoding="utf-8")
    required = [
        (controller, "LOCK_OK {path} sha256={digest}"),
        (controller, "unexpected = sorted(set(report[\"blockers\"]) - LOCK_BLOCKERS)"),
        (candidate, "--allow-generated-locks"),
        (candidate, "native_build_preflight.py --json --require-ready"),
        (build, "--locked --target x86_64-pc-windows-msvc"),
        (build, "--require-cargo-lock"),
        (baseline, "Cargo.lock files are intentionally excluded"),
    ]
    missing = [token for text, token in required if token not in text]
    if missing:
        raise SystemExit(f"FAIL — V112 lock handoff invariant missing: {missing}")
    if "generate-lockfile" in build or "BootstrapLock" in build:
        raise SystemExit("FAIL — V112 candidate build can still generate or bypass reviewed locks")
    print("OK — V112 lock handoff is explicit: prepare exact locks, print hashes for review, then build only with ready/locked provenance.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
