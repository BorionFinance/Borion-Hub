#!/usr/bin/env python3
"""Behaviorally prove lock preparation rolls back when the frozen toolchain changes mid-run."""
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


def main() -> int:
    spec = importlib.util.spec_from_file_location("borion_v122_controller", CONTROLLER)
    if spec is None or spec.loader is None:
        raise SystemExit("FAIL — controller import failed")
    controller = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(controller)
    with tempfile.TemporaryDirectory(prefix="borion-v122-") as td:
        root = Path(td)
        for relative in ("desktop-prototype/native-tauri", "desktop-prototype/native-rust", "desktop-prototype/tools"):
            (root / relative).mkdir(parents=True, exist_ok=True)
        for relative in ("desktop-prototype/native-tauri/Cargo.toml", "desktop-prototype/native-rust/Cargo.toml"):
            (root / relative).write_text('[package]\nname="fixture"\nversion="0.0.0"\n', encoding="utf-8")
        verifier = root / "VERIFY_CHECKPOINT.py"
        executable(verifier, "exit 0")
        python = root / "fake-python"
        executable(python, 'script=$1\nshift\nexec "$script" "$@"')
        preflight = root / "desktop-prototype/tools/native_build_preflight.py"
        counter = root / "counter"
        executable(
            preflight,
            f'ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)\nCOUNTFILE="{counter}"\n'
            'n=0; [ -f "$COUNTFILE" ] && n=$(cat "$COUNTFILE"); n=$((n+1)); printf "%s" "$n" > "$COUNTFILE"\n'
            'ver=1.98.0; [ "$n" -ge 2 ] && ver=1.98.1\n'
            'if [ -f "$ROOT/desktop-prototype/native-tauri/Cargo.lock" ] && [ -f "$ROOT/desktop-prototype/native-rust/Cargo.lock" ]; then ready=true; blockers="[]"; else ready=false; blockers="[\\"CARGO_LOCK_MISSING\\",\\"TAURI_CARGO_LOCK_MISSING\\",\\"NATIVE_RUST_CARGO_LOCK_MISSING\\"]"; fi\n'
            'printf "{\\"reportVersion\\":4,\\"ready\\":%s,\\"blockers\\":%s,\\"tools\\":{\\"rustc\\":{\\"path\\":\\"r\\",\\"version\\":\\"%s\\"},\\"cargo\\":{\\"path\\":\\"c\\",\\"version\\":\\"1.98.0\\"},\\"rustup\\":{\\"path\\":\\"u\\",\\"installedTargets\\":[\\"x86_64-pc-windows-msvc\\"]},\\"cl\\":{\\"path\\":\\"cl\\",\\"available\\":true},\\"tauri-cli\\":{\\"version\\":\\"2.11.4\\",\\"available\\":true},\\"cargo-audit\\":{\\"version\\":\\"0.99.0\\",\\"available\\":true}}}\\n" "$ready" "$blockers" "$ver"',
        )
        cargo = root / "fake-cargo"
        executable(cargo, '[ "$1" = generate-lockfile ]\nmanifest=$3\nprintf "%s\\n" "version = 4" "[[package]]" "name = \\\"fixture\\\"" "version = \\\"0.0.0\\\"" > "$(dirname -- "$manifest")/Cargo.lock"')
        try:
            controller.prepare(root, system_name="Windows", python=str(python), cargo=str(cargo))
        except RuntimeError as exc:
            if "toolchain changed" not in str(exc):
                raise SystemExit("FAIL — wrong V122 rejection: " + str(exc))
        else:
            raise SystemExit("FAIL — mid-preparation toolchain change was accepted")
        if any((root / relative).exists() for relative in controller.LOCKS):
            raise SystemExit("FAIL — V122 toolchain drift did not rollback newly generated locks")
    print("OK — V122 lock preparation binds one frozen toolchain fingerprint and transactionally rolls back on mid-run drift.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
