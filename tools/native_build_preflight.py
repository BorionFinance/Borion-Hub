#!/usr/bin/env python3
"""Read-only, fail-closed preflight for the frozen Borion Windows native build."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
from cargo_lock_policy import CargoLockPolicyError, validate_lock
from release_environment_policy import inspect_policy as inspect_release_environment

REPORT_VERSION = 4


def _component(freeze: dict, component_id: str) -> str:
    for item in freeze["components"]:
        if item["id"] == component_id:
            return str(item["version"]).split()[0]
    raise ValueError(f"missing frozen component: {component_id}")


def _which(name: str, env: dict[str, str]) -> str | None:
    return shutil.which(name, path=env.get("PATH"))


def _file_sha256(path: str | Path) -> str | None:
    candidate = Path(path)
    if candidate.is_symlink() or not candidate.is_file():
        return None
    digest = hashlib.sha256()
    try:
        with candidate.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _output(args: list[str], env: dict[str, str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, type(exc).__name__
    return proc.returncode, proc.stdout.strip()


def _version(text: str, tool: str) -> str | None:
    match = re.search(rf"(?:^|\s){re.escape(tool)}\s+(\d+\.\d+\.\d+)(?:\s|$)", text)
    return match.group(1) if match else None


def _project_checks(root: Path, freeze: dict) -> list[str]:
    tauri_dir = root / "native-tauri"
    required = [
        tauri_dir / "Cargo.toml",
        tauri_dir / "tauri.conf.json",
        tauri_dir / "capabilities" / "main.json",
        tauri_dir / "src" / "lib.rs",
        root / "native-rust" / "Cargo.toml",
        root / "frontend" / "borion.ico",
    ]
    errors = [f"missing:{path.relative_to(root).as_posix()}" for path in required if not path.is_file()]
    if errors:
        return errors
    cargo = tomllib.loads((tauri_dir / "Cargo.toml").read_text(encoding="utf-8"))
    dependencies = cargo.get("dependencies", {})
    expected = {
        "tauri": "=" + _component(freeze, "tauri"),
        "tauri-plugin-updater": "=" + _component(freeze, "tauri-updater"),
        "rusqlite": "=" + _component(freeze, "rusqlite"),
    }
    for name, wanted in expected.items():
        spec = dependencies.get(name)
        actual = spec.get("version") if isinstance(spec, dict) else spec
        if actual != wanted:
            errors.append(f"dependency:{name}:expected-{wanted}:actual-{actual}")
    if cargo.get("package", {}).get("rust-version") != _component(freeze, "rust"):
        errors.append("rust-version-drift")
    if dependencies.get("rusqlite", {}).get("features") != ["bundled"]:
        errors.append("rusqlite-not-bundled")
    if dependencies.get("borion-native-core-contract", {}).get("path") != "../native-rust":
        errors.append("native-contract-path-drift")
    build_dependencies = cargo.get("build-dependencies", {})
    expected_tauri_build = "=" + str(freeze["decision"]["tauriBuildVersion"])
    tauri_build_spec = build_dependencies.get("tauri-build")
    tauri_build_actual = tauri_build_spec.get("version") if isinstance(tauri_build_spec, dict) else tauri_build_spec
    if tauri_build_actual != expected_tauri_build:
        errors.append(f"dependency:tauri-build:expected-{expected_tauri_build}:actual-{tauri_build_actual}")
    toolchain_path = tauri_dir / "rust-toolchain.toml"
    if not toolchain_path.is_file():
        errors.append("rust-toolchain-missing")
    else:
        toolchain = tomllib.loads(toolchain_path.read_text(encoding="utf-8"))
        tc = toolchain.get("toolchain", {})
        if str(tc.get("channel")) != _component(freeze, "rust"):
            errors.append("rust-toolchain-channel-drift")
        targets = tc.get("targets") or []
        if targets != [str(freeze["decision"]["windowsTarget"])]:
            errors.append("rust-toolchain-target-drift")
    capability_path = tauri_dir / "capabilities" / "main.json"
    try:
        capability = json.loads(capability_path.read_text(encoding="utf-8"))
        perms = capability.get("permissions") or []
        forbidden = [x for x in perms if isinstance(x, str) and (x.startswith("fs:") or x.startswith("shell:") or x.startswith("updater:"))]
        if forbidden:
            errors.append("sealed-capability-generic-authority-drift")
    except (OSError, json.JSONDecodeError):
        errors.append("sealed-capability-invalid")
    return errors


def _lock_state(root: Path, relative: str, missing_blocker: str, invalid_blocker: str, blockers: list[str]) -> dict:
    lock = root / relative
    manifest = lock.with_name("Cargo.toml")
    if not os.path.lexists(lock):
        blockers.extend(["CARGO_LOCK_MISSING", missing_blocker])
        return {"present": False, "valid": False, "path": relative}
    try:
        return validate_lock(lock, manifest, relative)
    except CargoLockPolicyError as exc:
        blockers.extend(["CARGO_LOCK_INVALID", invalid_blocker])
        return {"present": True, "valid": False, "path": relative, "error": str(exc)}


def build_report(
    root: Path = ROOT,
    *,
    env: dict[str, str] | None = None,
    system_name: str | None = None,
) -> dict:
    root = root.resolve()
    env = dict(os.environ if env is None else env)
    system_name = platform.system() if system_name is None else system_name
    freeze_path = root / "release" / "STACK_FREEZE_TEMPLATE.json"
    if not freeze_path.is_file():
        raise ValueError("release/STACK_FREEZE_TEMPLATE.json missing")
    freeze = json.loads(freeze_path.read_text(encoding="utf-8"))
    expected_rust = _component(freeze, "rust")
    expected_tauri = _component(freeze, "tauri")
    expected_tauri_cli_raw = freeze.get("decision", {}).get("tauriCliVersion")
    expected_tauri_cli = str(expected_tauri_cli_raw).strip() if expected_tauri_cli_raw else None
    expected_target = str(freeze["decision"]["windowsTarget"])

    tools: dict[str, dict] = {}
    blockers: list[str] = []
    is_windows = system_name == "Windows"
    if not is_windows:
        blockers.append("NOT_WINDOWS")

    release_environment = inspect_release_environment(
        root,
        [root, root / "native-tauri", root / "native-rust"],
        env,
    )
    if release_environment.get("forbiddenEnvironmentOverrides"):
        blockers.append("RELEASE_ENVIRONMENT_OVERRIDE_PRESENT")
    if release_environment.get("cargoConfigurationFiles"):
        blockers.append("CARGO_CONFIG_OVERRIDE_PRESENT")

    # Discovery is cheap/read-only. Version/target subprocesses are Windows-only so a
    # Linux/macOS checkpoint verification cannot stall on Windows-oriented cargo subcommands.
    for name in ("rustc", "cargo", "rustup", "cl", "link", "rc", "mt"):
        path = _which(name, env)
        executable_sha256 = _file_sha256(path) if path is not None else None
        tools[name] = {"available": path is not None and executable_sha256 is not None, "path": path, "sha256": executable_sha256}
        if path is None or executable_sha256 is None:
            blockers.append(f"{name.upper()}_MISSING")

    installed_targets: list[str] = []
    if is_windows:
        if tools["rustc"]["available"]:
            rc, output = _output([str(tools["rustc"]["path"]), "--version"], env)
            actual = _version(output, "rustc") if rc == 0 else None
            tools["rustc"].update({"version": actual, "output": output})
            if actual != expected_rust:
                blockers.append("RUSTC_VERSION_MISMATCH")

        if tools["cargo"]["available"]:
            rc, output = _output([str(tools["cargo"]["path"]), "--version"], env)
            actual = _version(output, "cargo") if rc == 0 else None
            tools["cargo"].update({"version": actual, "output": output})
            if actual != expected_rust:
                blockers.append("CARGO_VERSION_MISMATCH")
            rc, output = _output([str(tools["cargo"]["path"]), "tauri", "--version"], env)
            match = re.search(r"(\d+\.\d+\.\d+)", output) if rc == 0 else None
            tauri_cli_version = match.group(1) if match else None
            tauri_cli_path = _which("cargo-tauri", env)
            tauri_cli_sha256 = _file_sha256(tauri_cli_path) if tauri_cli_path else None
            tools["tauri-cli"] = {
                "available": rc == 0 and tauri_cli_version is not None and tauri_cli_sha256 is not None,
                "version": tauri_cli_version,
                "output": output,
                "path": tauri_cli_path,
                "sha256": tauri_cli_sha256,
            }
            if tauri_cli_sha256 is None:
                blockers.append("TAURI_CLI_EXECUTABLE_MISSING")
            if expected_tauri_cli is None:
                blockers.append("TAURI_CLI_VERSION_UNFROZEN")
            elif tauri_cli_version != expected_tauri_cli:
                blockers.append("TAURI_CLI_VERSION_MISMATCH")
            rc, output = _output([str(tools["cargo"]["path"]), "audit", "--version"], env)
            audit_match = re.search(r"(\d+\.\d+\.\d+)", output) if rc == 0 else None
            cargo_audit_path = _which("cargo-audit", env)
            cargo_audit_sha256 = _file_sha256(cargo_audit_path) if cargo_audit_path else None
            tools["cargo-audit"] = {
                "available": rc == 0 and audit_match is not None and cargo_audit_sha256 is not None,
                "version": audit_match.group(1) if audit_match else None,
                "output": output,
                "path": cargo_audit_path,
                "sha256": cargo_audit_sha256,
            }
            if not tools["cargo-audit"]["available"]:
                blockers.append("CARGO_AUDIT_MISSING")
        else:
            tools["tauri-cli"] = {"available": False, "version": None}
            tools["cargo-audit"] = {"available": False, "version": None}
            blockers.append("CARGO_AUDIT_MISSING")
            if expected_tauri_cli is None:
                blockers.append("TAURI_CLI_VERSION_UNFROZEN")

        if tools["rustup"]["available"]:
            rc, output = _output([str(tools["rustup"]["path"]), "target", "list", "--installed"], env)
            if rc == 0:
                installed_targets = sorted(line.strip() for line in output.splitlines() if line.strip())
            tools["rustup"]["installedTargets"] = installed_targets
            if expected_target not in installed_targets:
                blockers.append("MSVC_TARGET_MISSING")
    else:
        # Fail closed without invoking cargo/rustup child processes on a non-Windows host.
        tools["tauri-cli"] = {"available": False, "version": None, "skipped": "non-Windows"}
        tools["cargo-audit"] = {"available": False, "version": None, "skipped": "non-Windows"}
        tools["rustup"]["installedTargets"] = []
        blockers.append("CARGO_AUDIT_MISSING")
        if expected_tauri_cli is None:
            blockers.append("TAURI_CLI_VERSION_UNFROZEN")

    project_errors = _project_checks(root, freeze)
    if project_errors:
        blockers.append("FROZEN_PROJECT_DRIFT")

    tauri_lock = _lock_state(
        root,
        "native-tauri/Cargo.lock",
        "TAURI_CARGO_LOCK_MISSING",
        "TAURI_CARGO_LOCK_INVALID",
        blockers,
    )
    rust_lock = _lock_state(
        root,
        "native-rust/Cargo.lock",
        "NATIVE_RUST_CARGO_LOCK_MISSING",
        "NATIVE_RUST_CARGO_LOCK_INVALID",
        blockers,
    )

    blockers = list(dict.fromkeys(blockers))
    return {
        "reportVersion": REPORT_VERSION,
        "ready": not blockers,
        "platform": system_name,
        "expected": {
            "rust": expected_rust,
            "cargo": expected_rust,
            "tauriRuntime": expected_tauri,
            "tauriCli": expected_tauri_cli,
            "target": expected_target,
        },
        "tools": tools,
        "cargoLock": dict(tauri_lock),
        "cargoLocks": {"nativeTauri": tauri_lock, "nativeRust": rust_lock},
        "releaseEnvironmentPolicy": release_environment,
        "frozenProject": {"ok": not project_errors, "errors": project_errors},
        "blockers": blockers,
        "nextCommandWhenReady": "cargo check --locked --target x86_64-pc-windows-msvc",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true", help="emit the complete machine-readable report")
    parser.add_argument("--require-ready", action="store_true", help="return non-zero while any blocker remains")
    args = parser.parse_args(argv)
    try:
        report = build_report()
    except (OSError, ValueError, json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
        print(f"FAIL — native build preflight could not inspect the project: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        if report["ready"]:
            print("READY — frozen Windows Rust/Tauri build prerequisites are present.")
        else:
            print("BLOCKED — " + ", ".join(report["blockers"]))
    return 1 if args.require_ready and not report["ready"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
