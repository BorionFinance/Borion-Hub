#!/usr/bin/env python3
"""Exercise native-build preflight success and fail-closed branches without Rust."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREFLIGHT = ROOT / "tools" / "native_build_preflight.py"


def load_module():
    spec = importlib.util.spec_from_file_location("borion_native_preflight", PREFLIGHT)
    if spec is None or spec.loader is None:
        raise SystemExit("FAIL — unable to load native build preflight")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_tool(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8", newline="\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def main() -> int:
    module = load_module()
    current = module.build_report(ROOT)
    if current.get("reportVersion") != 4 or current.get("frozenProject", {}).get("ok") is not True:
        raise SystemExit("FAIL — current preflight report schema/project validation failed")
    if current.get("ready"):
        raise SystemExit("FAIL — this environment must not be marked Windows native-build ready")
    if current.get("platform") != "Windows" and "NOT_WINDOWS" not in current.get("blockers", []):
        raise SystemExit("FAIL — non-Windows platform was not blocked")
    if "TAURI_CLI_VERSION_UNFROZEN" in current.get("blockers", []):
        raise SystemExit("FAIL — independently reviewed Tauri CLI freeze was not recognized")

    proc = subprocess.run(
        [sys.executable, str(PREFLIGHT), "--json"],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    emitted = json.loads(proc.stdout)
    if emitted["blockers"] != current["blockers"] or emitted["ready"] != current["ready"]:
        raise SystemExit("FAIL — CLI report differs from importable preflight result")

    with tempfile.TemporaryDirectory(prefix="borion-native-preflight-") as td:
        fixture = Path(td) / "project"
        shutil.copytree(ROOT / "native-tauri", fixture / "native-tauri")
        shutil.copytree(ROOT / "native-rust", fixture / "native-rust")
        shutil.copytree(ROOT / "release", fixture / "release")
        (fixture / "frontend").mkdir()
        shutil.copy2(ROOT / "frontend" / "borion.ico", fixture / "frontend" / "borion.ico")
        (fixture / "native-tauri" / "Cargo.lock").write_text('version = 4\n[[package]]\nname = "borion-desktop"\nversion = "0.11.0"\n', encoding="utf-8")
        (fixture / "native-rust" / "Cargo.lock").write_text('version = 4\n[[package]]\nname = "borion-native-core-contract"\nversion = "0.4.0"\n', encoding="utf-8")
        freeze_path = fixture / "release" / "STACK_FREEZE_TEMPLATE.json"
        freeze = json.loads(freeze_path.read_text(encoding="utf-8"))
        frozen_cli = str(freeze["decision"]["tauriCliVersion"])
        if frozen_cli != "2.11.4":
            raise SystemExit(f"FAIL — unexpected independently frozen CLI: {frozen_cli}")
        bin_dir = Path(td) / "bin"
        bin_dir.mkdir()
        fake_tool(
            bin_dir / "cargo",
            'if [ "$1" = "--version" ]; then echo "cargo 1.98.0 (fixture)"; '
            'elif [ "$1" = "tauri" ]; then echo "tauri-cli 2.11.4"; elif [ "$1" = "audit" ]; then echo "cargo-audit 0.99.0 (fixture)"; else exit 2; fi',
        )
        fake_tool(bin_dir / "cargo-tauri", 'echo "tauri-cli 2.11.4"')
        fake_tool(bin_dir / "cargo-audit", 'echo "cargo-audit 0.99.0 (fixture)"')
        fake_tool(bin_dir / "rustc", 'echo "rustc 1.98.0 (fixture)"')
        fake_tool(bin_dir / "rustup", 'echo "x86_64-pc-windows-msvc"')
        fake_tool(bin_dir / "cl", 'echo "Microsoft C/C++ fixture"')
        fake_tool(bin_dir / "link", 'echo "Microsoft Incremental Linker fixture"')
        fake_tool(bin_dir / "rc", 'echo "Microsoft Resource Compiler fixture"')
        fake_tool(bin_dir / "mt", 'echo "Microsoft Manifest Tool fixture"')
        env = {"PATH": str(bin_dir), "HOME": str(Path(td) / "home")}
        ready = module.build_report(fixture, env=env, system_name="Windows")
        if not ready["ready"] or ready["blockers"]:
            raise SystemExit(f"FAIL — complete synthetic Windows toolchain was blocked: {ready['blockers']}")
        for tool_name in ("rustc", "cargo", "rustup", "cl", "link", "rc", "mt", "tauri-cli", "cargo-audit"):
            state = ready["tools"].get(tool_name) or {}
            if not state.get("path") or not isinstance(state.get("sha256"), str) or len(state["sha256"]) != 64:
                raise SystemExit(f"FAIL — tool executable fingerprint missing: {tool_name}")

        fake_tool(
            bin_dir / "cargo",
            'if [ "$1" = "--version" ]; then echo "cargo 1.98.0 (fixture)"; '
            'elif [ "$1" = "tauri" ]; then echo "tauri-cli 2.11.3"; elif [ "$1" = "audit" ]; then echo "cargo-audit 0.99.0 (fixture)"; else exit 2; fi',
        )
        cli_mismatch = module.build_report(fixture, env=env, system_name="Windows")
        if cli_mismatch["ready"] or "TAURI_CLI_VERSION_MISMATCH" not in cli_mismatch["blockers"]:
            raise SystemExit("FAIL — wrong Tauri CLI version did not fail closed")
        fake_tool(
            bin_dir / "cargo",
            'if [ "$1" = "--version" ]; then echo "cargo 1.98.0 (fixture)"; '
            'elif [ "$1" = "tauri" ]; then echo "tauri-cli 2.11.4"; elif [ "$1" = "audit" ]; then echo "cargo-audit 0.99.0 (fixture)"; else exit 2; fi',
        )

        fake_tool(bin_dir / "rustc", 'echo "rustc 1.97.0 (fixture)"')
        mismatch = module.build_report(fixture, env=env, system_name="Windows")
        if mismatch["ready"] or "RUSTC_VERSION_MISMATCH" not in mismatch["blockers"]:
            raise SystemExit("FAIL — wrong Rust version did not fail closed")

        (fixture / "native-tauri" / "Cargo.lock").unlink()
        no_lock = module.build_report(fixture, env=env, system_name="Windows")
        if "CARGO_LOCK_MISSING" not in no_lock["blockers"] or "TAURI_CARGO_LOCK_MISSING" not in no_lock["blockers"]:
            raise SystemExit("FAIL — missing native-tauri Cargo.lock did not fail closed")
        (fixture / "native-tauri" / "Cargo.lock").write_text('version = 4\n[[package]]\nname = "borion-desktop"\nversion = "0.11.0"\n', encoding="utf-8")
        (fixture / "native-rust" / "Cargo.lock").unlink()
        no_core_lock = module.build_report(fixture, env=env, system_name="Windows")
        if "CARGO_LOCK_MISSING" not in no_core_lock["blockers"] or "NATIVE_RUST_CARGO_LOCK_MISSING" not in no_core_lock["blockers"]:
            raise SystemExit("FAIL — missing native-rust Cargo.lock did not fail closed")

    print(
        "OK — native build preflight: current blockers reported accurately; synthetic frozen Windows "
        "toolchain accepted; Rust drift and either missing Cargo.lock rejected."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
