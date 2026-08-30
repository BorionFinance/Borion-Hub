#!/usr/bin/env python3
"""Prove checkpoint integrity rejects links even when target bytes match."""
from __future__ import annotations

import hashlib
import importlib.util
import tempfile
from pathlib import Path

CHECKPOINT = Path(__file__).resolve().parents[2]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    verifier_path = CHECKPOINT / "VERIFY_CHECKPOINT.py"
    spec = importlib.util.spec_from_file_location("borion_v115_verifier", verifier_path)
    if spec is None or spec.loader is None:
        raise SystemExit("FAIL — verifier could not be imported")
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    with tempfile.TemporaryDirectory(prefix="borion-v115-") as td:
        base = Path(td)
        root = base / "project"
        root.mkdir()
        original = root / "original-input/base.zip"
        original.parent.mkdir()
        original.write_bytes(b"zip")
        sealed = root / "sealed.txt"
        sealed.write_bytes(b"same bytes")
        checksum = root / "PROJECT_FILE_SHA256SUMS.txt"
        checksum.write_text(f"{digest(original)}  original-input/base.zip\n{digest(sealed)}  sealed.txt\n", encoding="utf-8")
        verifier.ROOT = root
        verifier.CHECKSUM_FILE = checksum
        verifier.ORIGINAL_ZIP = original
        verifier.ORIGINAL_SHA256 = digest(original)
        verifier.verify_files()
        outside = base / "outside.txt"
        outside.write_bytes(sealed.read_bytes())
        sealed.unlink()
        try:
            sealed.symlink_to(outside)
        except OSError:
            source = verifier_path.read_text(encoding="utf-8")
            if "if p.is_symlink()" not in source or "Checkpoint symbolic link(s) are forbidden" not in source:
                raise SystemExit("FAIL — platform cannot create links and source invariant is missing")
            print("OK — V115 source rejects checkpoint links; platform did not permit behavioral symlink creation.")
            return 0
        try:
            verifier.verify_files()
        except SystemExit as exc:
            if "symbolic link" not in str(exc):
                raise SystemExit(f"FAIL — link failed for the wrong reason: {exc}") from exc
        else:
            raise SystemExit("FAIL — hash-matching symlink was accepted as sealed content")
    print("OK — V115 checkpoint integrity rejects symbolic files/directories before trusting whitelist hashes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
