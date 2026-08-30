#!/usr/bin/env python3
"""Shared fail-closed validation policy for reviewed Borion Cargo.lock files."""
from __future__ import annotations

import hashlib
import os
import tomllib
from pathlib import Path

MAX_LOCK_BYTES = 16 * 1024 * 1024
SUPPORTED_LOCK_VERSIONS = {3, 4}


class CargoLockPolicyError(RuntimeError):
    """Raised when a Cargo.lock or its owning manifest violates release policy."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_toml(path: Path, label: str) -> dict:
    if path.is_symlink() or not path.is_file():
        raise CargoLockPolicyError(f"expected regular non-link {label}: {path}")
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise CargoLockPolicyError(f"{label} is not valid UTF-8 TOML: {path}") from exc


def manifest_identity(manifest_path: Path) -> tuple[str, str]:
    manifest = _read_toml(manifest_path, "Cargo manifest")
    package = manifest.get("package")
    if not isinstance(package, dict):
        raise CargoLockPolicyError(f"Cargo manifest package table missing: {manifest_path}")
    name = package.get("name")
    version = package.get("version")
    if not isinstance(name, str) or not name.strip() or not isinstance(version, str) or not version.strip():
        raise CargoLockPolicyError(f"Cargo manifest package identity invalid: {manifest_path}")
    return name, version


def validate_lock(path: Path, manifest_path: Path, relative: Path | str) -> dict:
    """Validate one lock and return immutable facts suitable for evidence binding."""
    relative_text = Path(relative).as_posix() if not isinstance(relative, str) else relative.replace("\\", "/")
    if os.path.lexists(path) and path.is_symlink():
        raise CargoLockPolicyError(f"expected regular non-link lock file: {relative_text}")
    if not path.is_file():
        raise CargoLockPolicyError(f"expected regular non-link lock file: {relative_text}")
    size = path.stat().st_size
    if size <= 0 or size > MAX_LOCK_BYTES:
        raise CargoLockPolicyError(f"lock file size is invalid: {relative_text} ({size} bytes)")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise CargoLockPolicyError(f"lock file is not valid UTF-8 Cargo TOML: {relative_text}") from exc
    packages = data.get("package")
    lock_version = data.get("version")
    if lock_version not in SUPPORTED_LOCK_VERSIONS or not isinstance(packages, list) or not packages:
        raise CargoLockPolicyError(f"lock file structure is unsupported: {relative_text}")
    for package in packages:
        if (
            not isinstance(package, dict)
            or not isinstance(package.get("name"), str)
            or not package.get("name")
            or not isinstance(package.get("version"), str)
            or not package.get("version")
        ):
            raise CargoLockPolicyError(f"lock file contains an invalid package entry: {relative_text}")

    root_name, root_version = manifest_identity(manifest_path)
    root_matches = [
        package
        for package in packages
        if package.get("name") == root_name
        and package.get("version") == root_version
        and package.get("source") in (None, "")
    ]
    if len(root_matches) != 1:
        raise CargoLockPolicyError(
            f"lock file does not bind exactly one root package {root_name} {root_version}: {relative_text}"
        )

    return {
        "present": True,
        "valid": True,
        "path": relative_text,
        "sha256": _sha256(path),
        "size": size,
        "lockVersion": lock_version,
        "packageCount": len(packages),
        "rootPackage": {"name": root_name, "version": root_version},
    }
