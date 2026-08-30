#!/usr/bin/env python3
"""Require candidate/final gates to bind the exact lock hashes approved by preflight."""
from __future__ import annotations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
build = (ROOT / "release/windows/build_candidate.ps1").read_text(encoding="utf-8")
final = (ROOT / "tools/final_release_status.py").read_text(encoding="utf-8")
preflight = (ROOT / "tools/native_build_preflight.py").read_text(encoding="utf-8")


def main() -> int:
    for token in ["\"sha256\": _sha256(path)", "\"valid\": True", "REPORT_VERSION = 4"]:
        if token not in (ROOT / "tools/cargo_lock_policy.py").read_text(encoding="utf-8") + preflight:
            raise SystemExit("FAIL — V121 preflight lock hash fact missing: " + token)
    for token in [
        "native-tauri/Cargo.lock hash differs from same-run ready preflight.",
        "native-rust/Cargo.lock hash differs from same-run ready preflight.",
        "preflightCargoLockSha256=[string]$preflightTauriLock.sha256",
        "preflightNativeRustCargoLockSha256=[string]$preflightRustLock.sha256",
    ]:
        if token not in build:
            raise SystemExit("FAIL — V121 candidate lock/preflight binding missing: " + token)
    for token in [
        "native-tauri/Cargo.lock hash differs from same-run ready preflight",
        "native-rust/Cargo.lock hash differs from same-run ready preflight",
        "preflightCargoLockSha256",
        "preflightNativeRustCargoLockSha256",
    ]:
        if token not in final:
            raise SystemExit("FAIL — V121 final lock/preflight binding missing: " + token)
    print("OK — V121 exact Cargo.lock hashes are bound from ready preflight through candidate evidence and final release validation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
