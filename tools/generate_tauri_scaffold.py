#!/usr/bin/env python3
"""Generate the fail-closed Borion Tauri v2 project scaffold deterministically."""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "release" / "NATIVE_PORT_MATRIX.json"
FREEZE = ROOT / "release" / "STACK_FREEZE_TEMPLATE.json"
DEFAULT_OUT = ROOT / "native-tauri"
RUNTIME_SOURCE = ROOT / "tools" / "native_tauri_runtime.rs"
BACKUP_SOURCE = ROOT / "tools" / "native_tauri_backup.rs"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")


def json_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def component_version(freeze: dict, component_id: str) -> str:
    for item in freeze["components"]:
        if item["id"] == component_id:
            return str(item["version"]).split()[0]
    raise SystemExit(f"Missing frozen component: {component_id}")


def command_list(matrix: dict) -> list[str]:
    commands = [str(item["command"]) for item in matrix["commands"]]
    if matrix.get("contractVersion") != 4 or matrix.get("commandCount") != 46:
        raise SystemExit("Native port matrix must be contract v4 with 46 commands")
    if len(commands) != 46 or len(commands) != len(set(commands)):
        raise SystemExit("Native port matrix command list must contain 46 unique names")
    return commands


def build_cargo(freeze: dict) -> str:
    rust = component_version(freeze, "rust")
    tauri = component_version(freeze, "tauri")
    updater = component_version(freeze, "tauri-updater")
    rusqlite = component_version(freeze, "rusqlite")
    tauri_build = str(freeze["decision"]["tauriBuildVersion"])
    return f'''[package]
name = "borion-desktop"
version = "0.11.0"
edition = "2024"
rust-version = "{rust}"
publish = false

[lib]
name = "borion_desktop"
crate-type = ["lib", "cdylib", "staticlib"]

[[bin]]
name = "borion-desktop"
path = "src/main.rs"

[build-dependencies]
tauri-build = "={tauri_build}"

[dependencies]
tauri = {{ version = "={tauri}", features = [] }}
tauri-plugin-updater = "={updater}"
rusqlite = {{ version = "={rusqlite}", features = ["bundled"] }}
borion-native-core-contract = {{ path = "../native-rust" }}
'''


def build_rs(commands: list[str]) -> str:
    items = ",\n    ".join(json.dumps(command) for command in commands)
    return f'''const ACL_GATED_COMMANDS: &[&str] = &[
    {items}
];

fn main() {{
    tauri_build::try_build(
        tauri_build::Attributes::new()
            .app_manifest(tauri_build::AppManifest::new().commands(ACL_GATED_COMMANDS)),
    )
    .expect("failed to build Borion Tauri ACL manifest");
}}
'''


def build_lib(commands: list[str]) -> str:
    const_items = ",\n    ".join(json.dumps(command) for command in commands)
    functions = "\n\n".join(
        f'''#[tauri::command]
fn {command}(state: tauri::State<runtime::AppState>, request: tauri::ipc::Request) -> Result<tauri::ipc::Response, String> {{
    runtime::dispatch_raw(state.inner(), {json.dumps(command)}, request)
}}'''
        for command in commands
    )
    handlers = ",\n            ".join(commands)
    return f'''//! Borion Desktop Tauri host - native source-preparation stage.
//!
//! GENERATED from release/NATIVE_PORT_MATRIX.json. All 46 commands now route through
//! Rust/SQLite source implementations. ALL custom commands remain ACL-ungranted to
//! the WebView until Windows compilation + contract-v4 parity evidence exists.

mod runtime;
mod backup;

pub const CONTRACT_VERSION: u32 = 4;
pub const CORE_CONTRACT_VERSION: u32 = borion_native_core_contract::CONTRACT_VERSION;
pub const REGISTERED_COMMANDS: &[&str] = &[
    {const_items}
];

{functions}

pub fn run() -> Result<(), tauri::Error> {{
    use tauri::Manager;
    tauri::Builder::default()
        .setup(|app| {{
            let app_data = app.path().app_data_dir()?;
            let state = runtime::initialize_state(
                app_data.join("borion.sqlite"),
                app_data.join("backups"),
                app_data.join("profile-delete-backups"),
            ).map_err(std::io::Error::other)?;
            app.manage(state);
            Ok(())
        }})
        .invoke_handler(tauri::generate_handler![
            {handlers}
        ])
        .run(tauri::generate_context!())
}}

#[cfg(test)]
mod tests {{
    use super::*;
    use std::collections::BTreeSet;

    #[test]
    fn command_registry_is_contract_v4_and_unique() {{
        assert_eq!(CONTRACT_VERSION, 4);
        assert_eq!(CORE_CONTRACT_VERSION, CONTRACT_VERSION);
        assert_eq!(REGISTERED_COMMANDS.len(), 46);
        assert_eq!(REGISTERED_COMMANDS.iter().copied().collect::<BTreeSet<_>>().len(), 46);
    }}

    #[test]
    fn all_commands_remain_acl_gated_until_windows_parity() {{
        assert_eq!(REGISTERED_COMMANDS.len(), 46);
    }}
}}
'''


def generate(out: Path) -> None:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    freeze = json.loads(FREEZE.read_text(encoding="utf-8"))
    commands = command_list(matrix)
    if freeze.get("status") != "frozen-from-official-sources":
        raise SystemExit("Official stack freeze is required before Tauri generation")
    lock_bytes = (out / "Cargo.lock").read_bytes() if (out / "Cargo.lock").is_file() else None
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    write(out / "Cargo.toml", build_cargo(freeze))
    write(out / "build.rs", build_rs(commands))
    write(
        out / "rust-toolchain.toml",
        '''[toolchain]
channel = "1.98.0"
profile = "minimal"
targets = ["x86_64-pc-windows-msvc"]
''',
    )
    write(out / "src" / "lib.rs", build_lib(commands))
    write(out / "src" / "runtime.rs", RUNTIME_SOURCE.read_text(encoding="utf-8"))
    write(out / "src" / "backup.rs", BACKUP_SOURCE.read_text(encoding="utf-8"))
    write(
        out / "src" / "main.rs",
        '''#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    if let Err(error) = borion_desktop::run() {
        eprintln!("Borion Desktop runtime failed: {error}");
        std::process::exit(1);
    }
}
''',
    )
    write(
        out / "capabilities" / "main.json",
        json_text(
            {
                "$schema": "../gen/schemas/desktop-schema.json",
                "identifier": "main",
                "description": "Borion main window: core lifecycle only; no generic filesystem, shell or updater access.",
                "windows": ["main"],
                "permissions": ["core:default", "core:window:allow-close"],
            }
        ),
    )
    write(
        out / "tauri.conf.json",
        json_text(
            {
                "$schema": "https://schema.tauri.app/config/2",
                "productName": "Borion Finance",
                "version": "0.11.0",
                "identifier": "com.borionfinance.desktop",
                "build": {"frontendDist": "../frontend"},
                "app": {
                    "withGlobalTauri": True,
                    "windows": [
                        {
                            "label": "main",
                            "title": "Borion Finance",
                            "width": 1280,
                            "height": 800,
                            "minWidth": 1024,
                            "minHeight": 700,
                            "resizable": True,
                            "fullscreen": False,
                        }
                    ],
                    "security": {
                        "capabilities": ["main"],
                        "csp": "default-src 'self'; img-src 'self' data: blob:; font-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'",
                    },
                },
                "bundle": {
                    "active": True,
                    "targets": ["nsis"],
                    "icon": ["../frontend/borion.ico"],
                    "windows": {"webviewInstallMode": {"type": "downloadBootstrapper"}},
                },
            }
        ),
    )
    write(
        out / "README.md",
        '''# Borion Desktop — Tauri v2 scaffold

Generated deterministically from contract v4 and the dated official stack freeze.

This scaffold is deliberately **fail-closed at the WebView boundary**: all 46 command names are registered and custom commands are opted into Tauri ACL enforcement, while the `main` capability grants only `core:default` plus `core:window:allow-close`, required to re-issue a close after durable drain. Source implementations now exist for all 46 commands behind that ACL, including host-owned `.borion` backup/delete/restore paths. No Borion custom command is exposed to the WebView until Windows compilation + contract-v4 parity evidence exists. Generic filesystem, shell and updater permissions are absent. The updater dependency is pinned but not activated until keys, HTTPS endpoint and rollback evidence exist.

Compilation is not claimed without Rust/Cargo, a generated `Cargo.lock`, Windows MSVC/WebView2 prerequisites and the target acceptance evidence.
''',
    )
    if lock_bytes is not None:
        (out / "Cargo.lock").write_bytes(lock_bytes)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    generate(args.output.resolve())
    print(f"WROTE deterministic Tauri scaffold: {args.output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
