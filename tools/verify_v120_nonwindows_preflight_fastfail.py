#!/usr/bin/env python3
"""Prove non-Windows preflight never executes Rust/Cargo child processes."""
from __future__ import annotations
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREFLIGHT = ROOT / "tools/native_build_preflight.py"


def main() -> int:
    spec = importlib.util.spec_from_file_location("borion_v120_preflight", PREFLIGHT)
    if spec is None or spec.loader is None:
        raise SystemExit("FAIL — preflight import failed")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    def forbidden(*_args, **_kwargs):
        raise AssertionError("non-Windows preflight executed a child process")
    module._output = forbidden
    report = module.build_report(ROOT, env={"PATH": ""}, system_name="Linux")
    if report.get("reportVersion") != 4 or report.get("ready") is not False or "NOT_WINDOWS" not in report.get("blockers", []):
        raise SystemExit("FAIL — non-Windows preflight did not fail closed")
    if "CARGO_AUDIT_MISSING" not in report.get("blockers", []):
        raise SystemExit("FAIL — historical cargo-audit fail-closed blocker was lost")
    if (report.get("tools", {}).get("cargo-audit") or {}).get("skipped") != "non-Windows":
        raise SystemExit("FAIL — non-Windows skip state is not explicit")
    print("OK — V120 non-Windows preflight fails closed without invoking Windows Rust/Tauri/cargo-audit subprocesses.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
