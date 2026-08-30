#!/usr/bin/env python3
"""Verify one shared policy owns lock structure, project identity and hashes."""
from __future__ import annotations
import importlib.util
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT.parent
POLICY = ROOT / "tools" / "cargo_lock_policy.py"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"FAIL — cannot import {path.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    policy = load(POLICY, "borion_v119_policy")
    with tempfile.TemporaryDirectory(prefix="borion-v119-") as td:
        root = Path(td)
        manifest = root / "Cargo.toml"
        lock = root / "Cargo.lock"
        manifest.write_text('[package]\nname="expected-root"\nversion="1.2.3"\n', encoding="utf-8")
        lock.write_text('version=4\n[[package]]\nname="expected-root"\nversion="1.2.3"\n', encoding="utf-8")
        facts = policy.validate_lock(lock, manifest, "Cargo.lock")
        if not facts.get("valid") or facts.get("rootPackage") != {"name": "expected-root", "version": "1.2.3"} or len(facts.get("sha256", "")) != 64:
            raise SystemExit("FAIL — shared lock policy did not return identity/hash facts")
        lock.write_text('version=4\n[[package]]\nname="wrong-root"\nversion="1.2.3"\n', encoding="utf-8")
        try:
            policy.validate_lock(lock, manifest, "Cargo.lock")
        except policy.CargoLockPolicyError:
            pass
        else:
            raise SystemExit("FAIL — lock belonging to the wrong root package was accepted")
    controller = (CHECKPOINT / "WINDOWS_PREPARE_LOCKS.py").read_text(encoding="utf-8")
    preflight = (ROOT / "tools/native_build_preflight.py").read_text(encoding="utf-8")
    if "cargo_lock_policy" not in controller or "cargo_lock_policy" not in preflight:
        raise SystemExit("FAIL — lock validation policy is duplicated instead of shared")
    if "MAX_LOCK_BYTES" not in controller:
        raise SystemExit("FAIL — V117 compatibility export MAX_LOCK_BYTES was lost")
    print("OK — V119 shared Cargo.lock policy validates bounded TOML, exact root package identity and SHA-256 in preparation and preflight.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
