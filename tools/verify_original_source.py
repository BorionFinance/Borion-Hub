#!/usr/bin/env python3
"""Fail if protected source/ differs byte-for-byte from the embedded 7.12.6 ZIP."""
from __future__ import annotations
import hashlib
import sys
import zipfile
from pathlib import Path

PROTOTYPE = Path(__file__).resolve().parents[1]
PROJECT = PROTOTYPE.parent
SOURCE = PROJECT / "source"
ORIGINAL_DIR = PROJECT / "original-input"

def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def main() -> int:
    zips = sorted(ORIGINAL_DIR.glob("*.zip"))
    if len(zips) != 1:
        print(f"FAIL — expected exactly one original ZIP in {ORIGINAL_DIR}, found {len(zips)}", file=sys.stderr)
        return 2
    if not SOURCE.is_dir():
        print(f"FAIL — protected source directory missing: {SOURCE}", file=sys.stderr)
        return 2
    original = zips[0]
    with zipfile.ZipFile(original, "r") as zf:
        entries = [x for x in zf.infolist() if not x.is_dir()]
        names = [x.filename.replace("\\", "/").lstrip("/") for x in entries]
        # Some archives wrap all files in one folder. Strip it only when every file shares it.
        first_parts = {n.split("/", 1)[0] for n in names if "/" in n}
        common_prefix = next(iter(first_parts)) + "/" if len(first_parts) == 1 and all(n.startswith(next(iter(first_parts)) + "/") for n in names) else ""
        zip_hashes = {}
        for info, name in zip(entries, names):
            rel = name[len(common_prefix):] if common_prefix and name.startswith(common_prefix) else name
            zip_hashes[rel] = sha_bytes(zf.read(info))
    source_hashes = {p.relative_to(SOURCE).as_posix(): sha_file(p) for p in SOURCE.rglob("*") if p.is_file()}
    missing = sorted(set(zip_hashes) - set(source_hashes))
    extra = sorted(set(source_hashes) - set(zip_hashes))
    changed = sorted(k for k in set(zip_hashes) & set(source_hashes) if zip_hashes[k] != source_hashes[k])
    if missing or extra or changed:
        print(f"FAIL — source drift: zip={len(zip_hashes)} source={len(source_hashes)} missing={len(missing)} extra={len(extra)} changed={len(changed)}", file=sys.stderr)
        for label, items in (("missing", missing), ("extra", extra), ("changed", changed)):
            if items:
                print(f"  {label}: {items[:10]}", file=sys.stderr)
        return 1
    print(f"OK — protected Borion 7.12.6 source is byte-identical: {len(zip_hashes)}/{len(source_hashes)} files, 0 differences; original SHA-256={sha_file(original)}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
