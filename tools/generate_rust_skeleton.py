#!/usr/bin/env python3
from __future__ import annotations
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from core.borion_core import SCHEMA_SQL

VECTOR = ROOT / "port-contract" / "core-v6-vectors.json"
DEFAULT_OUT = ROOT / "native-rust"
TEMPLATES = ROOT / "tools" / "native_rust_templates"


def rs_string(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")


def build_lib(vector: dict) -> str:
    surface = vector["surface"]
    fixed = ",\n    ".join(rs_string(x) for x in surface["fixedCommands"])
    families = ",\n    ".join(
        f"({rs_string(name)}, {rs_string(path)})" for name, path in sorted(surface["entityFamilies"].items())
    )
    collections = ",\n    ".join(rs_string(x) for x in surface["syncableCollectionPaths"])
    return f'''//! Borion native-core contract skeleton.
//!
//! GENERATED from port-contract/core-v6-vectors.json (contract v4).
//! This crate intentionally has no third-party dependencies. It freezes small,
//! security-critical primitives plus strict JSON/domain guards before the SQLite/Tauri host is compiled.

pub mod json;
pub mod sha256;
pub mod domain;
pub mod archive;

pub use json::{{canonical_json, number_f64, parse_json, parse_json_bytes, JsonError, JsonValue}};
pub use sha256::{{sha256, sha256_hex, Sha256State}};

pub const CONTRACT_VERSION: u32 = 4;
pub const SCHEMA_VERSION: u32 = {int(vector["prototypeSchemaVersion"])};

pub const FIXED_COMMANDS: &[&str] = &[
    {fixed}
];

pub const ENTITY_FAMILIES: &[(&str, &str)] = &[
    {families}
];

pub const SYNCABLE_COLLECTION_PATHS: &[&str] = &[
    {collections}
];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ContractError {{
    InvalidMoney,
    MoneyOverflow,
    WalAlignment,
}}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WalByteOrder {{
    Little,
    Big,
}}

/// Dependency-free ROUND_HALF_UP parser for ordinary decimal money strings.
///
/// This is the primitive frozen by contract v4. The future IPC layer may accept
/// JSON numbers too, but must first render/normalize them deterministically and
/// then produce the same cents as the Python oracle.
pub fn money_to_cents(input: &str) -> Result<i64, ContractError> {{
    let s = input.trim();
    if s.is_empty() {{ return Err(ContractError::InvalidMoney); }}
    let (negative, unsigned) = if let Some(rest) = s.strip_prefix('-') {{
        (true, rest)
    }} else if let Some(rest) = s.strip_prefix('+') {{
        (false, rest)
    }} else {{
        (false, s)
    }};
    if unsigned.is_empty() {{ return Err(ContractError::InvalidMoney); }}

    let exponent_pos = unsigned.find('e').or_else(|| unsigned.find('E'));
    let (mantissa, exponent) = if let Some(pos) = exponent_pos {{
        let m = &unsigned[..pos];
        let e = &unsigned[pos + 1..];
        if m.contains('e') || m.contains('E') || e.is_empty() || e.contains('e') || e.contains('E') {{
            return Err(ContractError::InvalidMoney);
        }}
        let exp = e.parse::<i64>().map_err(|_| ContractError::InvalidMoney)?;
        (m, exp)
    }} else {{
        (unsigned, 0i64)
    }};
    let mut pieces = mantissa.split('.');
    let whole = pieces.next().unwrap_or("");
    let frac = pieces.next().unwrap_or("");
    if pieces.next().is_some() || whole.is_empty() {{ return Err(ContractError::InvalidMoney); }}
    if !whole.bytes().all(|b| b.is_ascii_digit()) || !frac.bytes().all(|b| b.is_ascii_digit()) {{
        return Err(ContractError::InvalidMoney);
    }}

    // Decimal ROUND_HALF_UP to cents, performed on the decimal digits instead of
    // binary f64. `cut` is the number of source digits that remain after scaling
    // by 100. The first discarded digit decides the half-up increment.
    let digits = format!("{{whole}}{{frac}}");
    let cut = i64::try_from(whole.len()).map_err(|_| ContractError::MoneyOverflow)?
        .checked_add(exponent).and_then(|x| x.checked_add(2)).ok_or(ContractError::MoneyOverflow)?;
    let mut cents_text = String::new();
    let mut round_up = false;
    if cut <= 0 {{
        round_up = cut == 0 && digits.as_bytes().first().is_some_and(|b| *b >= b'5');
        cents_text.push('0');
    }} else {{
        let cut_usize = usize::try_from(cut).map_err(|_| ContractError::MoneyOverflow)?;
        if cut_usize >= digits.len() {{
            cents_text.push_str(&digits);
            let zeros = cut_usize - digits.len();
            // Values with hundreds of expansion zeros cannot fit i64 cents.
            if zeros > 40 {{ return Err(ContractError::MoneyOverflow); }}
            cents_text.extend(std::iter::repeat_n('0', zeros));
        }} else {{
            cents_text.push_str(&digits[..cut_usize]);
            round_up = digits.as_bytes()[cut_usize] >= b'5';
        }}
    }}
    let trimmed = cents_text.trim_start_matches('0');
    let magnitude_text = if trimmed.is_empty() {{ "0" }} else {{ trimmed }};
    let mut magnitude = magnitude_text.parse::<i128>().map_err(|_| ContractError::MoneyOverflow)?;
    if round_up {{ magnitude = magnitude.checked_add(1).ok_or(ContractError::MoneyOverflow)?; }}
    let signed = if negative {{ magnitude.checked_neg().ok_or(ContractError::MoneyOverflow)? }} else {{ magnitude }};
    i64::try_from(signed).map_err(|_| ContractError::MoneyOverflow)
}}

/// SQLite WAL rolling checksum, matching the Python oracle and SQLite's WAL
/// checksum algorithm over an even number of 32-bit words.
pub fn wal_checksum(data: &[u8], order: WalByteOrder, seed: (u32, u32)) -> Result<(u32, u32), ContractError> {{
    if data.len() % 8 != 0 {{ return Err(ContractError::WalAlignment); }}
    let (mut s1, mut s2) = seed;
    for pair in data.chunks_exact(8) {{
        let a = [pair[0], pair[1], pair[2], pair[3]];
        let b = [pair[4], pair[5], pair[6], pair[7]];
        let w1 = match order {{ WalByteOrder::Little => u32::from_le_bytes(a), WalByteOrder::Big => u32::from_be_bytes(a) }};
        let w2 = match order {{ WalByteOrder::Little => u32::from_le_bytes(b), WalByteOrder::Big => u32::from_be_bytes(b) }};
        s1 = s1.wrapping_add(w1).wrapping_add(s2);
        s2 = s2.wrapping_add(w2).wrapping_add(s1);
    }}
    Ok((s1, s2))
}}

/// Comparison helper for host-owned destinations. Windows is case-insensitive;
/// separators are normalized before comparison. Real host code must canonicalize
/// absolute paths too before using this primitive as a final collision check.
pub fn normalize_path_for_compare(path: &str) -> String {{
    path.replace('\\\\', "/").trim_end_matches('/').to_ascii_lowercase()
}}

pub fn destination_collides(destination: &str, protected: &[&str]) -> bool {{
    let d = normalize_path_for_compare(destination);
    protected.iter().any(|p| normalize_path_for_compare(p) == d)
}}
'''


def build_tests(vector: dict) -> str:
    money_lines = []
    for item in vector["moneyToCents"]["rounding"]:
        money_lines.append(f'        ({rs_string(item["input"])}, {int(item["expected"]) }i64),')
    wal_lines = []
    for item in vector["walChecksum"]["vectors"]:
        order = "WalByteOrder::Little" if item["byteOrder"] == "little" else "WalByteOrder::Big"
        data = ", ".join(f"0x{b:02x}" for b in bytes.fromhex(item["hex"]))
        s1, s2 = item["seed"]
        e1, e2 = item["expected"]
        wal_lines.append(
            f"        (&[{data}], {order}, ({s1}u32, {s2}u32), ({e1}u32, {e2}u32)),"
        )
    return f'''use borion_native_core_contract::*;

#[test]
fn frozen_surface_counts() {{
    assert_eq!(CONTRACT_VERSION, 4);
    assert_eq!(SCHEMA_VERSION, 6);
    assert_eq!(FIXED_COMMANDS.len(), 13);
    assert_eq!(ENTITY_FAMILIES.len(), 11);
    assert_eq!(SYNCABLE_COLLECTION_PATHS.len(), 29);
}}

#[test]
fn money_vectors_match_contract_v4() {{
    let cases: &[(&str, i64)] = &[
{chr(10).join(money_lines)}
    ];
    for (input, expected) in cases {{
        assert_eq!(money_to_cents(input), Ok(*expected), "input={{input}}");
    }}
    for invalid in ["NaN", "Infinity", "-Infinity", "not-a-number", ""] {{
        assert!(money_to_cents(invalid).is_err(), "invalid={{invalid}}");
    }}
}}

#[test]
fn wal_vectors_match_contract_v4() {{
    let cases: &[(&[u8], WalByteOrder, (u32,u32), (u32,u32))] = &[
{chr(10).join(wal_lines)}
    ];
    for (data, order, seed, expected) in cases {{
        assert_eq!(wal_checksum(data, *order, *seed), Ok(*expected));
    }}
    assert_eq!(wal_checksum(&[0u8; 7], WalByteOrder::Little, (0,0)), Err(ContractError::WalAlignment));
}}

#[test]
fn host_path_collision_primitive_is_case_and_separator_safe() {{
    let protected = ["C:/Borion/borion.sqlite", "C:/Borion/borion.sqlite-wal", "C:/Borion/borion.sqlite-shm"];
    assert!(destination_collides("c:\\\\borion\\\\BORION.SQLITE", &protected));
    assert!(destination_collides("C:/Borion/borion.sqlite-wal", &protected));
    assert!(!destination_collides("C:/Borion/Backups/manual.borion", &protected));
}}
'''


def generate(out: Path):
    vector = json.loads(VECTOR.read_text(encoding="utf-8"))
    if vector.get("contractVersion") != 4:
        raise SystemExit("Port contract v4 required before Rust generation")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    write(out / "Cargo.toml", '''[package]\nname = "borion-native-core-contract"\nversion = "0.4.0"\nedition = "2021"\npublish = false\n\n[lib]\npath = "src/lib.rs"\n''')
    write(out / "src" / "lib.rs", build_lib(vector))
    for name in ("json.rs", "sha256.rs", "domain.rs", "archive.rs"):
        write(out / "src" / name, (TEMPLATES / name).read_text(encoding="utf-8"))
    write(out / "tests" / "contract.rs", build_tests(vector) + (TEMPLATES / "extra_contract_tests.rs").read_text(encoding="utf-8"))
    write(out / "schema_v6.sql", SCHEMA_SQL.strip() + "\n")
    write(out / "README.md", '''# Borion Native Rust Contract Skeleton\n\nGenerated from native-port contract v4. This is **not** the final Tauri host and is not claimed to have been compiled in environments without Rust/Cargo.\n\nIt freezes dependency-free primitives first: IPC surface constants, money rounding, WAL checksum, host path-collision normalization, strict UTF-8 JSON/canonicalization, SHA-256, reference audit/Data Guard primitives, shared CRUD mutation semantics, and the exact SQLite v6 DDL. `tools/verify_rust_skeleton.py` regenerates this directory byte-for-byte, proves DDL parity with the 30 SQLite objects in the contract, and runs `cargo test --offline` automatically whenever Cargo is available.\n''')


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    generate(args.output.resolve())
    print(f"WROTE deterministic Rust skeleton: {args.output.resolve()}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
