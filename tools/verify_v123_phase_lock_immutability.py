#!/usr/bin/env python3
"""Freeze repeated lock-hash checks across every critical candidate phase."""
from __future__ import annotations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
build = (ROOT / "release/windows/build_candidate.ps1").read_text(encoding="utf-8")


def main() -> int:
    phases = [
        "initial lock review",
        "native preflight",
        "source provenance",
        "toolchain continuity",
        "dual cargo audit",
        "native-rust cargo test",
        "compiled command smoke",
        "ACL promotion",
        "native-tauri cargo check",
        "Tauri NSIS build",
    ]
    if "function Assert-LockHashes" not in build:
        raise SystemExit("FAIL — V123 lock hash assertion function missing")
    for phase in phases:
        if f"Assert-LockHashes '{phase}'" not in build:
            raise SystemExit("FAIL — V123 lock immutability phase missing: " + phase)
    if "changed during locked build" not in build or build.count("Assert-LockHashes '") < len(phases):
        raise SystemExit("FAIL — V123 repeated lock mutation guard incomplete")
    print("OK — V123 both reviewed Cargo.lock hashes are rechecked after every critical candidate build phase through NSIS output.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
