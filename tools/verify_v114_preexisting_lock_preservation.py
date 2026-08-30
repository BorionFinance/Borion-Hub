#!/usr/bin/env python3
"""Prove rollback never deletes or changes a lock that predated the run."""
from __future__ import annotations

import importlib.util
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT.parent
VALID = b'version = 4\n[[package]]\nname = "kept"\nversion = "1.0.0"\n'


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"FAIL — could not import {path.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    controller = load(CHECKPOINT / "WINDOWS_PREPARE_LOCKS.py", "borion_v114_controller")
    smoke = load(ROOT / "tools/verify_v109_lock_controller_smoke.py", "borion_v114_fixture")
    with tempfile.TemporaryDirectory(prefix="borion-v114-") as td:
        project = Path(td)
        python, cargo = smoke.fixture(project, fail_second=True)
        first = project / controller.LOCKS[0]
        first.write_bytes(VALID)
        try:
            controller.prepare(project, system_name="Windows", python=python, cargo=cargo)
        except RuntimeError:
            pass
        else:
            raise SystemExit("FAIL — failing second lock generation was accepted")
        if first.read_bytes() != VALID:
            raise SystemExit("FAIL — rollback changed or deleted the pre-existing lock")
        if (project / controller.LOCKS[1]).exists():
            raise SystemExit("FAIL — rollback retained the newly written failed lock")
    print("OK — V114 rollback preserves byte-identical pre-existing locks while removing only new failed-run output.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
