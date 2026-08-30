#!/usr/bin/env python3
"""Exercise UTF-8, TOML, schema and size validation for Cargo locks."""
from __future__ import annotations

import importlib.util
import tempfile
from pathlib import Path

CHECKPOINT = Path(__file__).resolve().parents[2]
VALID = 'version = 4\n[[package]]\nname = "fixture"\nversion = "1.0.0"\n'


def main() -> int:
    path = CHECKPOINT / "WINDOWS_PREPARE_LOCKS.py"
    spec = importlib.util.spec_from_file_location("borion_v117_controller", path)
    if spec is None or spec.loader is None:
        raise SystemExit("FAIL — controller could not be imported")
    controller = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(controller)
    with tempfile.TemporaryDirectory(prefix="borion-v117-") as td:
        root = Path(td)
        lock = root / "Cargo.lock"
        (root / "Cargo.toml").write_text('[package]\nname = "fixture"\nversion = "1.0.0"\n', encoding="utf-8")
        lock.write_text(VALID, encoding="utf-8")
        controller.validate_lock(lock, Path("Cargo.lock"))
        invalid = [b"", b"not = [toml", b"version = 2\n[[package]]\nname='x'\nversion='1'\n", b"version = 4\n"]
        for index, payload in enumerate(invalid):
            lock.write_bytes(payload)
            try:
                controller.validate_lock(lock, Path(f"invalid-{index}.lock"))
            except RuntimeError:
                pass
            else:
                raise SystemExit(f"FAIL — malformed lock case {index} was accepted")
        lock.write_bytes(b"x")
        with lock.open("r+b") as stream:
            stream.truncate(controller.MAX_LOCK_BYTES + 1)
        try:
            controller.validate_lock(lock, Path("oversized.lock"))
        except RuntimeError:
            pass
        else:
            raise SystemExit("FAIL — oversized lock was accepted")
    print("OK — V117 only bounded UTF-8 Cargo.lock TOML with version 3/4 and package entries is accepted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
