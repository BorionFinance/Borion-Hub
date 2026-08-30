#!/usr/bin/env python3
"""Verify the lock controller is Windows-only, exact-path and fail-closed."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "WINDOWS_PREPARE_LOCKS.py").read_text(encoding="utf-8")


def main() -> int:
    required = [
        'Path("desktop-prototype/native-tauri/Cargo.lock")',
        'Path("desktop-prototype/native-rust/Cargo.lock")',
        'system_name != "Windows"',
        '"--hash-only", "--allow-generated-locks"',
        '"generate-lockfile", "--manifest-path"',
        "set(report[\"blockers\"]) - LOCK_BLOCKERS",
        "preflight(root, python, require_ready=True)",
        "preexisting = {relative: os.path.lexists(root / relative) for relative in LOCKS}",
        "lock.unlink()",
        "partial lock cleanup failed",
    ]
    missing = [token for token in required if token not in TEXT]
    if missing:
        raise SystemExit(f"FAIL — V108 lock controller invariant missing: {missing}")
    forbidden = ["shell=True", "rmtree", "rm -", "del /", "http://", "https://"]
    present = [token for token in forbidden if token.lower() in TEXT.lower()]
    if present:
        raise SystemExit(f"FAIL — V108 lock controller contains broad deletion/network/shell primitive: {present}")
    print("OK — V108 lock preparation is Windows-only, exact-path, no-shell and rolls back only files it created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
