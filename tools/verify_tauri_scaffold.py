#!/usr/bin/env python3
"""Verify deterministic Tauri scaffolding, frozen dependencies and least privilege."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAFFOLD = ROOT / "native-tauri"
GENERATOR = ROOT / "tools" / "generate_tauri_scaffold.py"
MATRIX = json.loads((ROOT / "release" / "NATIVE_PORT_MATRIX.json").read_text(encoding="utf-8"))
FREEZE = json.loads((ROOT / "release" / "STACK_FREEZE_TEMPLATE.json").read_text(encoding="utf-8"))


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and "target" not in path.relative_to(root).parts and path.name != "Cargo.lock"
    }


def frozen(component_id: str) -> str:
    for item in FREEZE["components"]:
        if item["id"] == component_id:
            return str(item["version"]).split()[0]
    raise SystemExit(f"FAIL — missing stack component {component_id}")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="borion-tauri-a-") as a, tempfile.TemporaryDirectory(prefix="borion-tauri-b-") as b:
        for destination in (a, b):
            subprocess.run([sys.executable, str(GENERATOR), "--output", destination], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        generated_a = tree_bytes(Path(a))
        generated_b = tree_bytes(Path(b))
        committed = tree_bytes(SCAFFOLD)
    if generated_a != generated_b:
        raise SystemExit("FAIL — Tauri scaffold generator is nondeterministic")
    if committed != generated_a:
        missing = sorted(set(generated_a) - set(committed))
        extra = sorted(set(committed) - set(generated_a))
        changed = sorted(k for k in set(committed) & set(generated_a) if committed[k] != generated_a[k])
        raise SystemExit(f"FAIL — committed Tauri scaffold drift: missing={missing}, extra={extra}, changed={changed}")

    cargo = tomllib.loads((SCAFFOLD / "Cargo.toml").read_text(encoding="utf-8"))
    dependencies = cargo["dependencies"]
    if cargo["package"].get("rust-version") != frozen("rust"):
        raise SystemExit("FAIL — Rust MSRV does not match frozen stable version")
    expected = {
        "tauri": f'={frozen("tauri")}',
        "tauri-plugin-updater": f'={frozen("tauri-updater")}',
        "rusqlite": f'={frozen("rusqlite")}',
    }
    for name, version in expected.items():
        spec = dependencies.get(name)
        actual = spec.get("version") if isinstance(spec, dict) else spec
        if actual != version:
            raise SystemExit(f"FAIL — {name} is not exactly pinned to {version}")
    if dependencies["rusqlite"].get("features") != ["bundled"]:
        raise SystemExit("FAIL — deterministic Windows SQLite must use rusqlite bundled")
    if dependencies.get("borion-native-core-contract", {}).get("path") != "../native-rust":
        raise SystemExit("FAIL — Tauri host must reuse the verified native core primitives")
    if cargo["build-dependencies"].get("tauri-build") != f'={FREEZE["decision"]["tauriBuildVersion"]}':
        raise SystemExit("FAIL — tauri-build is not exactly pinned")

    config = json.loads((SCAFFOLD / "tauri.conf.json").read_text(encoding="utf-8"))
    capability = json.loads((SCAFFOLD / "capabilities" / "main.json").read_text(encoding="utf-8"))
    if config.get("build", {}).get("frontendDist") != "../frontend":
        raise SystemExit("FAIL — Tauri must embed the tested local frontend")
    if config.get("app", {}).get("security", {}).get("capabilities") != ["main"]:
        raise SystemExit("FAIL — only the explicit main capability may be enabled")
    if capability.get("windows") != ["main"] or capability.get("permissions") != ["core:default", "core:window:allow-close"]:
        raise SystemExit("FAIL — main capability must grant core:default only")
    forbidden = ("fs:", "shell:", "updater:", "http:", "process:")
    if any(str(permission).startswith(forbidden) for permission in capability.get("permissions", [])):
        raise SystemExit("FAIL — generic filesystem/shell/updater/http/process permission exposed")
    csp = config["app"]["security"].get("csp", "")
    if "default-src 'self'" not in csp or "connect-src 'self'" not in csp or "unsafe-eval" in csp:
        raise SystemExit("FAIL — offline CSP is missing or unsafe")
    if config.get("bundle", {}).get("targets") != ["nsis"]:
        raise SystemExit("FAIL — frozen primary Windows installer must be NSIS")
    install_mode = config["bundle"]["windows"].get("webviewInstallMode", {})
    if install_mode.get("type") != "downloadBootstrapper":
        raise SystemExit("FAIL — WebView2 Evergreen bootstrapper policy not configured")

    commands = [item["command"] for item in MATRIX["commands"]]
    build_rs = (SCAFFOLD / "build.rs").read_text(encoding="utf-8")
    if "tauri_build::try_build(" not in build_rs or "AppManifest::new().commands(ACL_GATED_COMMANDS)" not in build_rs:
        raise SystemExit("FAIL — custom commands are not opted into Tauri ACL enforcement")
    acl_match = re.search(r"const ACL_GATED_COMMANDS: &\[&str\] = &\[(.*?)\];", build_rs, flags=re.DOTALL)
    if not acl_match:
        raise SystemExit("FAIL — Tauri ACL command manifest is missing")
    acl_commands = re.findall(r'"(desktop_[a-z0-9_]+)"', acl_match.group(1))
    if acl_commands != commands:
        raise SystemExit("FAIL — Tauri ACL command manifest must exactly match the 46-command matrix")

    rust = (SCAFFOLD / "src" / "lib.rs").read_text(encoding="utf-8")
    registered = re.findall(
        r'^fn (desktop_[a-z0-9_]+)\(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request\) -> Result<tauri::ipc::Response, String>',
        rust,
        flags=re.MULTILINE,
    )
    if registered != commands:
        raise SystemExit("FAIL — generated Tauri command functions do not exactly match the 46-command matrix")
    if rust.count("runtime::dispatch_raw(state.inner(),") != 46:
        raise SystemExit("FAIL — every Tauri wrapper must route through the raw strict runtime dispatcher")
    if "borion_native_core_contract::CONTRACT_VERSION" not in rust:
        raise SystemExit("FAIL — Tauri scaffold is not linked to the verified native core contract crate")
    runtime = (SCAFFOLD / "src" / "runtime.rs").read_text(encoding="utf-8")
    prepared = {item["command"] for item in MATRIX["commands"] if item["rustNativeStatus"] == "source-prepared-uncompiled"}
    if prepared != set(commands) or MATRIX.get("sourcePreparedCommandCount") != 46 or MATRIX.get("nativePortPendingCommandCount") != 0:
        raise SystemExit("FAIL — native matrix must record exactly 46 source-prepared and 0 source-pending commands")
    if MATRIX.get("compiledParityPassedCommandCount") != 0 or MATRIX.get("webviewGrantedCommandCount") != 0:
        raise SystemExit("FAIL — uncompiled source may not be marked parity-passed or WebView-granted")
    if "NativePortPending" in runtime:
        raise SystemExit("FAIL — source-preparation claims 46/46 but runtime still contains NativePortPending")
    required_runtime = (
        "InvokeBody::Raw",
        "parse_json_bytes",
        "TransactionBehavior::Immediate",
        "replace_profile_payload",
        "newly_introduced_reference_issues",
        "validate_profile_transition",
        "reindex_profile",
        "command_create_backup",
        "command_delete_profile",
        "command_restore_deleted_profile",
    )
    for token in required_runtime:
        if token not in runtime:
            raise SystemExit(f"FAIL — native source-preparation primitive missing: {token}")
    for unsafe_fragment in ("std::process::Command", "Command::new(", "shell::"):
        if unsafe_fragment in rust or unsafe_fragment in runtime:
            raise SystemExit(f"FAIL — unsafe generic host execution authority in scaffold: {unsafe_fragment}")

    compile_status = "deferred-no-cargo"
    if shutil.which("cargo") and shutil.which("rustc"):
        if (SCAFFOLD / "Cargo.lock").is_file():
            subprocess.run(["cargo", "check", "--locked", "--offline"], cwd=SCAFFOLD, check=True)
            compile_status = "cargo-check-locked-offline-passed"
        else:
            compile_status = "deferred-no-lockfile"
    print(
        "OK — deterministic Tauri v2 scaffold: 46/46 source-prepared commands remain ACL-gated, exact frozen dependencies, "
        "NSIS/WebView2 Evergreen, custom-command ACL opt-in, minimal core + close-after-drain capability, offline CSP; " + compile_status + "."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
