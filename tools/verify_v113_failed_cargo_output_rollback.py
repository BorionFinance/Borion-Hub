#!/usr/bin/env python3
"""Prove a lock written by a failing cargo process is still removed."""
from __future__ import annotations

import importlib.util
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT.parent


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"FAIL — could not import {path.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    controller = load(CHECKPOINT / "WINDOWS_PREPARE_LOCKS.py", "borion_v113_controller")
    smoke = load(ROOT / "tools/verify_v109_lock_controller_smoke.py", "borion_v113_fixture")
    with tempfile.TemporaryDirectory(prefix="borion-v113-") as td:
        project = Path(td)
        python, cargo = smoke.fixture(project, fail_second=True)
        try:
            controller.prepare(project, system_name="Windows", python=python, cargo=cargo)
        except RuntimeError:
            pass
        else:
            raise SystemExit("FAIL — cargo failure after writing a lock was accepted")
        if any((project / relative).exists() for relative in controller.LOCKS):
            raise SystemExit("FAIL — cargo failure left one or more newly written locks")
    print("OK — V113 locks written before a cargo failure are tracked from the initial snapshot and removed transactionally.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
