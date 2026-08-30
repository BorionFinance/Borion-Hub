#!/usr/bin/env python3
from __future__ import annotations
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUST = ROOT / "native-rust"
GEN = ROOT / "tools" / "generate_rust_skeleton.py"
VECTOR = ROOT / "port-contract" / "core-v6-vectors.json"


def tree_digest(root: Path):
    items = []
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        items.append((rel, hashlib.sha256(path.read_bytes()).hexdigest()))
    return items


def main():
    vector = json.loads(VECTOR.read_text(encoding="utf-8"))
    if vector.get("contractVersion") != 4:
        print("FAIL — Rust skeleton requires contract v4", file=sys.stderr); return 2
    if not RUST.is_dir():
        print("FAIL — native-rust directory missing", file=sys.stderr); return 2
    with tempfile.TemporaryDirectory(prefix="borion_rust_verify_") as td:
        regenerated = Path(td) / "native-rust"
        subprocess.run([sys.executable, str(GEN), "--output", str(regenerated)], cwd=str(ROOT), check=True, stdout=subprocess.DEVNULL)
        if tree_digest(regenerated) != tree_digest(RUST):
            print("FAIL — committed Rust skeleton drifted from deterministic generator", file=sys.stderr); return 1

    # Execute generated DDL using the same SQLite engine available to the proof,
    # then compare every non-internal table/index name and SQL to contract v4.
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript((RUST / "schema_v6.sql").read_text(encoding="utf-8"))
        rows = conn.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master WHERE type IN ('table','index') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY type,name"
        ).fetchall()
    finally:
        conn.close()
    actual = [{"type": str(r[0]), "name": str(r[1]), "table": str(r[2]), "sql": str(r[3])} for r in rows]
    expected = (vector.get("sqliteSchema") or {}).get("objects") or []
    if actual != expected:
        print("FAIL — Rust schema_v6.sql does not recreate exact contract-v4 SQLite schema", file=sys.stderr); return 1

    cargo = shutil.which("cargo")
    if cargo:
        proc = subprocess.run([cargo, "test", "--offline"], cwd=str(RUST), text=True, capture_output=True)
        if proc.returncode != 0:
            sys.stderr.write(proc.stdout + proc.stderr)
            print("FAIL — cargo test --offline failed", file=sys.stderr); return proc.returncode
        cargo_status = "cargo test --offline passed"
    else:
        cargo_status = "Cargo unavailable in this environment; compile gate deferred, not marked passed"

    print("OK — Rust skeleton deterministic; schema v6 reproduces 18 tables + 12 indexes exactly; " + cargo_status + ".")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
