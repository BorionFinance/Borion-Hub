#!/usr/bin/env python3
"""Prove the integrity exception is limited to the two generated Cargo locks."""
from __future__ import annotations

import hashlib
import importlib.util
import tempfile
from pathlib import Path

CHECKPOINT = Path(__file__).resolve().parents[2]
VERIFIER = CHECKPOINT / "VERIFY_CHECKPOINT.py"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expect_failure(callable_) -> None:
    try:
        callable_()
    except SystemExit:
        return
    raise SystemExit("FAIL — integrity verifier accepted an unapproved extra file")


def main() -> int:
    spec = importlib.util.spec_from_file_location("borion_v107_verifier", VERIFIER)
    if spec is None or spec.loader is None:
        raise SystemExit("FAIL — verifier could not be imported")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected_locks = {
        "desktop-prototype/native-tauri/Cargo.lock",
        "desktop-prototype/native-rust/Cargo.lock",
    }
    if module.ALLOWED_GENERATED_LOCKS != expected_locks:
        raise SystemExit("FAIL — generated-lock allowlist is not exact")

    with tempfile.TemporaryDirectory(prefix="borion-v107-") as td:
        root = Path(td)
        baseline = root / "sealed.txt"
        original = root / "original-input/base.zip"
        original.parent.mkdir(parents=True)
        baseline.write_text("sealed\n", encoding="utf-8")
        original.write_bytes(b"zip-fixture")
        checksum = root / "PROJECT_FILE_SHA256SUMS.txt"
        checksum.write_text(
            f"{digest(original)}  original-input/base.zip\n{digest(baseline)}  sealed.txt\n",
            encoding="utf-8",
        )
        module.ROOT = root
        module.CHECKSUM_FILE = checksum
        module.ORIGINAL_ZIP = original
        module.ORIGINAL_SHA256 = digest(original)
        module.verify_files()
        for relative in sorted(expected_locks):
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# generated lock\n", encoding="utf-8")
        expect_failure(module.verify_files)
        module.verify_files(allow_generated_locks=True)
        extra = root / "desktop-prototype/native-tauri/unreviewed.txt"
        extra.write_text("extra", encoding="utf-8")
        expect_failure(lambda: module.verify_files(allow_generated_locks=True))

    print("OK — V107 integrity permits only the two generated Cargo.lock paths and still rejects every other extra file.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
