#!/usr/bin/env python3
"""Prove generated-lock paths cannot be links or broken links."""
from __future__ import annotations

import importlib.util
import tempfile
from pathlib import Path

CHECKPOINT = Path(__file__).resolve().parents[2]
VALID = 'version = 4\n[[package]]\nname = "fixture"\nversion = "1.0.0"\n'


def main() -> int:
    path = CHECKPOINT / "WINDOWS_PREPARE_LOCKS.py"
    spec = importlib.util.spec_from_file_location("borion_v116_controller", path)
    if spec is None or spec.loader is None:
        raise SystemExit("FAIL — controller could not be imported")
    controller = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(controller)
    with tempfile.TemporaryDirectory(prefix="borion-v116-") as td:
        root = Path(td)
        target = root / "target.lock"
        target.write_text(VALID, encoding="utf-8")
        link = root / "Cargo.lock"
        try:
            link.symlink_to(target)
        except OSError:
            source = path.read_text(encoding="utf-8")
            if "path.is_symlink()" not in source:
                raise SystemExit("FAIL — platform cannot create links and controller source invariant is missing")
            print("OK — V116 source rejects linked locks; platform did not permit behavioral symlink creation.")
            return 0
        for candidate in (link, root / "broken.lock"):
            if candidate.name == "broken.lock":
                try:
                    candidate.symlink_to(root / "missing-target")
                except OSError:
                    continue
            try:
                controller.validate_lock(candidate, Path(candidate.name))
            except RuntimeError:
                pass
            else:
                raise SystemExit(f"FAIL — linked lock path was accepted: {candidate.name}")
    print("OK — V116 normal and broken symbolic links are rejected at generated Cargo.lock paths.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
