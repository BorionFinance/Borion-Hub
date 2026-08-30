#!/usr/bin/env python3
"""Verify the offline wheel, manifest, metadata and bundled ISC license."""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor"
MANIFEST = VENDOR / "VENDORED_DEPENDENCIES.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if payload.get("schemaVersion") != 1 or len(payload.get("dependencies", [])) != 1:
        raise SystemExit("FAIL — invalid vendored dependency manifest")
    item = payload["dependencies"][0]
    expected = {
        "name": "rarfile",
        "version": "4.5",
        "filename": "rarfile-4.5-py3-none-any.whl",
        "sha256": "c74341f4b9a3a3ebb35ef396d59daf059eb028f34995a7162950a41d97b84de9",
        "license": "ISC",
        "licenseFile": "rarfile-LICENSE.txt",
    }
    for key, value in expected.items():
        if item.get(key) != value:
            raise SystemExit(f"FAIL — vendored manifest mismatch for {key}")

    wheel = VENDOR / item["filename"]
    license_file = VENDOR / item["licenseFile"]
    if sha256(wheel) != item["sha256"]:
        raise SystemExit("FAIL — vendored rarfile wheel SHA-256 mismatch")
    license_text = license_file.read_text(encoding="utf-8")
    if "Permission to use, copy, modify" not in license_text or "THE SOFTWARE IS PROVIDED \"AS IS\"" not in license_text:
        raise SystemExit("FAIL — bundled rarfile ISC license is incomplete")

    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        required = {
            "rarfile.py",
            "rarfile-4.5.dist-info/METADATA",
            "rarfile-4.5.dist-info/WHEEL",
            "rarfile-4.5.dist-info/RECORD",
            "rarfile-4.5.dist-info/licenses/LICENSE",
        }
        if not required.issubset(names):
            raise SystemExit("FAIL — vendored rarfile wheel is missing required metadata")
        metadata = archive.read("rarfile-4.5.dist-info/METADATA").decode("utf-8")
        if "Name: rarfile\n" not in metadata or "Version: 4.5\n" not in metadata or "License: ISC\n" not in metadata:
            raise SystemExit("FAIL — vendored rarfile wheel identity/license metadata mismatch")

    print("OK — V96 offline rarfile 4.5 wheel, SHA-256, metadata and ISC license are verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
