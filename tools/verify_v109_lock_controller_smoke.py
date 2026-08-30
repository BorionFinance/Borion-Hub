#!/usr/bin/env python3
"""Behaviorally exercise successful and failed lock preparation without Rust."""
from __future__ import annotations

import importlib.util
import stat
import tempfile
from pathlib import Path

CHECKPOINT = Path(__file__).resolve().parents[2]
CONTROLLER = CHECKPOINT / "WINDOWS_PREPARE_LOCKS.py"


def executable(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\nset -eu\n" + body + "\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def fixture(root: Path, *, fail_second: bool) -> tuple[str, str]:
    for relative in ("desktop-prototype/native-tauri", "desktop-prototype/native-rust", "desktop-prototype/tools"):
        (root / relative).mkdir(parents=True, exist_ok=True)
    for relative in ("desktop-prototype/native-tauri/Cargo.toml", "desktop-prototype/native-rust/Cargo.toml"):
        (root / relative).write_text("[package]\nname='fixture'\nversion='0.0.0'\n", encoding="utf-8")
    verifier = root / "VERIFY_CHECKPOINT.py"
    executable(verifier, "exit 0")
    python = root / "fake-python"
    executable(python, 'script=$1\nshift\nexec "$script" "$@"')
    preflight = root / "desktop-prototype/tools/native_build_preflight.py"
    executable(
        preflight,
        "ROOT=$(CDPATH= cd -- \"$(dirname -- \"$0\")/../..\" && pwd)\n"
        "if [ -f \"$ROOT/desktop-prototype/native-tauri/Cargo.lock\" ] && [ -f \"$ROOT/desktop-prototype/native-rust/Cargo.lock\" ]; then "
        "printf '%s\\n' '{\"reportVersion\":4,\"ready\":true,\"blockers\":[]}' ; else "
        "printf '%s\\n' '{\"reportVersion\":4,\"ready\":false,\"blockers\":[\"CARGO_LOCK_MISSING\",\"TAURI_CARGO_LOCK_MISSING\",\"NATIVE_RUST_CARGO_LOCK_MISSING\"]}' ; fi",
    )
    cargo = root / "fake-cargo"
    failure = "case \"$manifest\" in *native-rust*) exit 9;; esac\n" if fail_second else ""
    executable(
        cargo,
        "[ \"$1\" = generate-lockfile ]\n[ \"$2\" = --manifest-path ]\nmanifest=$3\n"
        + "printf '%s\\n' 'version = 4' '[[package]]' 'name = \"fixture\"' 'version = \"0.0.0\"' > \"$(dirname -- \"$manifest\")/Cargo.lock\"\n"
        + failure,
    )
    return str(python), str(cargo)


def main() -> int:
    spec = importlib.util.spec_from_file_location("borion_v109_locks", CONTROLLER)
    if spec is None or spec.loader is None:
        raise SystemExit("FAIL — controller could not be imported")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    with tempfile.TemporaryDirectory(prefix="borion-v109-ok-") as td:
        root = Path(td)
        python, cargo = fixture(root, fail_second=False)
        rows = module.prepare(root, system_name="Windows", python=python, cargo=cargo)
        if len(rows) != 2 or not all((root / relative).is_file() for relative in module.LOCKS):
            raise SystemExit("FAIL — successful preparation did not create and report both locks")

    with tempfile.TemporaryDirectory(prefix="borion-v109-fail-") as td:
        root = Path(td)
        python, cargo = fixture(root, fail_second=True)
        try:
            module.prepare(root, system_name="Windows", python=python, cargo=cargo)
        except RuntimeError:
            pass
        else:
            raise SystemExit("FAIL — failed second lock generation was accepted")
        if any((root / relative).exists() for relative in module.LOCKS):
            raise SystemExit("FAIL — controller left a partial lock set after failure")

    print("OK — V109 lock controller creates both locks, reaches ready state and removes its partial output on failure.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
