#!/usr/bin/env python3
"""Fail-closed release environment/config policy for Borion Cargo builds."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

POLICY_VERSION = 1

EXACT_FORBIDDEN = {
    # Rust/Cargo compiler selection and flags.
    "RUSTFLAGS", "CARGO_ENCODED_RUSTFLAGS", "RUSTC", "RUSTDOC", "RUSTDOCFLAGS",
    "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER", "RUSTUP_TOOLCHAIN", "RUSTC_BOOTSTRAP",
    "CARGO_HOME", "CARGO_BUILD_TARGET", "CARGO_BUILD_RUSTC", "CARGO_BUILD_RUSTDOC",
    "CARGO_BUILD_RUSTC_WRAPPER", "CARGO_BUILD_RUSTC_WORKSPACE_WRAPPER",
    "CARGO_BUILD_JOBS", "CARGO_INCREMENTAL",
    # Python helper injection.
    "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONINSPECT", "PYTHONBREAKPOINT", "PYTHONUSERBASE",
    # Native compiler/linker flag injection. INCLUDE/LIB/LIBPATH are intentionally allowed because vcvars sets them.
    "CC", "CXX", "AR", "CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS", "CL", "_CL_", "LINK",
}

FORBIDDEN_PREFIXES = (
    "CARGO_PROFILE_", "CARGO_REGISTRIES_", "CARGO_SOURCE_", "CARGO_NET_", "CARGO_HTTP_",
    "CC_", "CXX_", "AR_", "CFLAGS_", "CXXFLAGS_", "CPPFLAGS_", "LDFLAGS_",
    "HOST_CC", "HOST_CXX", "HOST_AR", "HOST_CFLAGS", "HOST_CXXFLAGS",
    "TARGET_CC", "TARGET_CXX", "TARGET_AR", "TARGET_CFLAGS", "TARGET_CXXFLAGS",
)


def _norm_env(env: dict[str, str] | None) -> dict[str, str]:
    source = os.environ if env is None else env
    return {str(k).upper(): str(v) for k, v in source.items()}


def forbidden_overrides(env: dict[str, str] | None = None) -> list[str]:
    e = _norm_env(env)
    found: set[str] = set()
    for name, value in e.items():
        if not value.strip():
            continue
        if name == "CARGO_TARGET_DIR":
            continue
        if name in EXACT_FORBIDDEN:
            found.add(name)
            continue
        if name.startswith("CARGO_TARGET_"):
            found.add(name)
            continue
        if any(name.startswith(prefix) for prefix in FORBIDDEN_PREFIXES):
            found.add(name)
    return sorted(found)


def _cargo_home(env: dict[str, str] | None) -> Path | None:
    e = _norm_env(env)
    raw = e.get("CARGO_HOME")
    if raw and raw.strip():
        return Path(raw).expanduser()
    home = e.get("USERPROFILE") or e.get("HOME")
    if home and home.strip():
        return Path(home).expanduser() / ".cargo"
    try:
        return Path.home() / ".cargo"
    except Exception:
        return None


def _candidate_config_paths(working_dirs: list[Path], env: dict[str, str] | None) -> list[Path]:
    candidates: set[Path] = set()
    for start in working_dirs:
        try:
            current = start.resolve()
        except OSError:
            current = start.absolute()
        while True:
            candidates.add(current / ".cargo" / "config.toml")
            candidates.add(current / ".cargo" / "config")
            parent = current.parent
            if parent == current:
                break
            current = parent
    cargo_home = _cargo_home(env)
    if cargo_home is not None:
        candidates.add(cargo_home / "config.toml")
        candidates.add(cargo_home / "config")
    return sorted(candidates, key=lambda p: str(p).lower())


def cargo_config_files(working_dirs: list[Path], env: dict[str, str] | None = None) -> list[str]:
    found: list[str] = []
    for path in _candidate_config_paths(working_dirs, env):
        try:
            if path.is_file() or path.is_symlink():
                found.append(str(path.resolve(strict=False)))
        except OSError:
            found.append(str(path.absolute()))
    return sorted(set(found), key=str.lower)


def context_fingerprint(env: dict[str, str] | None = None) -> str:
    e = _norm_env(env)
    selected = {
        key: e.get(key, "")
        for key in ("PATH", "PATHEXT", "SYSTEMROOT", "COMSPEC", "USERPROFILE", "HOME")
    }
    raw = json.dumps(selected, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def inspect_policy(root: Path, working_dirs: list[Path] | None = None, env: dict[str, str] | None = None) -> dict:
    root = root.resolve()
    dirs = [root] if not working_dirs else [Path(p).resolve() for p in working_dirs]
    overrides = forbidden_overrides(env)
    configs = cargo_config_files(dirs, env)
    return {
        "policyVersion": POLICY_VERSION,
        "clean": not overrides and not configs,
        "forbiddenEnvironmentOverrides": overrides,
        "cargoConfigurationFiles": configs,
        "environmentContextSha256": context_fingerprint(env),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--working-dir", type=Path, action="append", default=[])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--require-clean", action="store_true")
    a = ap.parse_args()
    report = inspect_policy(a.root, a.working_dir or [a.root])
    text = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    print(text if a.json else json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if a.require_clean and not report["clean"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
