//! Borion native-core contract skeleton.
//!
//! GENERATED from port-contract/core-v6-vectors.json (contract v4).
//! This crate intentionally has no third-party dependencies. It freezes small,
//! security-critical primitives plus strict JSON/domain guards before the SQLite/Tauri host is compiled.

pub mod json;
pub mod sha256;
pub mod domain;
pub mod archive;

pub use json::{canonical_json, number_f64, parse_json, parse_json_bytes, JsonError, JsonValue};
pub use sha256::{sha256, sha256_hex, Sha256State};

pub const CONTRACT_VERSION: u32 = 4;
pub const SCHEMA_VERSION: u32 = 6;

pub const FIXED_COMMANDS: &[&str] = &[
    "desktop_load_account",
    "desktop_health_check",
    "desktop_audit_references",
    "desktop_save_profile",
    "desktop_save_profiles",
    "desktop_save_config",
    "desktop_create_profile",
    "desktop_delete_profile",
    "desktop_list_deleted_profiles",
    "desktop_restore_deleted_profile",
    "desktop_apply_compound",
    "desktop_list_compound_operations",
    "desktop_create_backup"
];

pub const ENTITY_FAMILIES: &[(&str, &str)] = &[
    ("account", "contas"),
    ("boleto", "boletos"),
    ("card", "cartoes"),
    ("check", "cheques.items"),
    ("fixed_expense", "fixas"),
    ("goal", "metas"),
    ("reserve_box", "reservas.boxes"),
    ("reserve_move", "reservas.moves"),
    ("subscription", "assinaturas"),
    ("transaction", "transacoes"),
    ("transfer", "transferencias")
];

pub const SYNCABLE_COLLECTION_PATHS: &[&str] = &[
    "transacoes",
    "tags",
    "refunds",
    "fixas",
    "fixaPagamentos",
    "estornos",
    "liquidez",
    "bens",
    "contas",
    "cartoes",
    "boletos",
    "transferencias",
    "agenda",
    "metas",
    "notificacoes",
    "assinaturas",
    "assinaturaCobrancas",
    "importBatches",
    "accountMigrationReview",
    "investimentos.emCaixa",
    "investimentos.ativos",
    "moedasEstrangeiras.positions",
    "moedasEstrangeiras.moves",
    "moedasEstrangeiras.rateHistory",
    "reservas.boxes",
    "reservas.moves",
    "reservas.monthlyReports",
    "cheques.items",
    "notes.items"
];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ContractError {
    InvalidMoney,
    MoneyOverflow,
    WalAlignment,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WalByteOrder {
    Little,
    Big,
}

/// Dependency-free ROUND_HALF_UP parser for ordinary decimal money strings.
///
/// This is the primitive frozen by contract v4. The future IPC layer may accept
/// JSON numbers too, but must first render/normalize them deterministically and
/// then produce the same cents as the Python oracle.
pub fn money_to_cents(input: &str) -> Result<i64, ContractError> {
    let s = input.trim();
    if s.is_empty() { return Err(ContractError::InvalidMoney); }
    let (negative, unsigned) = if let Some(rest) = s.strip_prefix('-') {
        (true, rest)
    } else if let Some(rest) = s.strip_prefix('+') {
        (false, rest)
    } else {
        (false, s)
    };
    if unsigned.is_empty() { return Err(ContractError::InvalidMoney); }

    let exponent_pos = unsigned.find('e').or_else(|| unsigned.find('E'));
    let (mantissa, exponent) = if let Some(pos) = exponent_pos {
        let m = &unsigned[..pos];
        let e = &unsigned[pos + 1..];
        if m.contains('e') || m.contains('E') || e.is_empty() || e.contains('e') || e.contains('E') {
            return Err(ContractError::InvalidMoney);
        }
        let exp = e.parse::<i64>().map_err(|_| ContractError::InvalidMoney)?;
        (m, exp)
    } else {
        (unsigned, 0i64)
    };
    let mut pieces = mantissa.split('.');
    let whole = pieces.next().unwrap_or("");
    let frac = pieces.next().unwrap_or("");
    if pieces.next().is_some() || whole.is_empty() { return Err(ContractError::InvalidMoney); }
    if !whole.bytes().all(|b| b.is_ascii_digit()) || !frac.bytes().all(|b| b.is_ascii_digit()) {
        return Err(ContractError::InvalidMoney);
    }

    // Decimal ROUND_HALF_UP to cents, performed on the decimal digits instead of
    // binary f64. `cut` is the number of source digits that remain after scaling
    // by 100. The first discarded digit decides the half-up increment.
    let digits = format!("{whole}{frac}");
    let cut = i64::try_from(whole.len()).map_err(|_| ContractError::MoneyOverflow)?
        .checked_add(exponent).and_then(|x| x.checked_add(2)).ok_or(ContractError::MoneyOverflow)?;
    let mut cents_text = String::new();
    let mut round_up = false;
    if cut <= 0 {
        round_up = cut == 0 && digits.as_bytes().first().is_some_and(|b| *b >= b'5');
        cents_text.push('0');
    } else {
        let cut_usize = usize::try_from(cut).map_err(|_| ContractError::MoneyOverflow)?;
        if cut_usize >= digits.len() {
            cents_text.push_str(&digits);
            let zeros = cut_usize - digits.len();
            // Values with hundreds of expansion zeros cannot fit i64 cents.
            if zeros > 40 { return Err(ContractError::MoneyOverflow); }
            cents_text.extend(std::iter::repeat_n('0', zeros));
        } else {
            cents_text.push_str(&digits[..cut_usize]);
            round_up = digits.as_bytes()[cut_usize] >= b'5';
        }
    }
    let trimmed = cents_text.trim_start_matches('0');
    let magnitude_text = if trimmed.is_empty() { "0" } else { trimmed };
    let mut magnitude = magnitude_text.parse::<i128>().map_err(|_| ContractError::MoneyOverflow)?;
    if round_up { magnitude = magnitude.checked_add(1).ok_or(ContractError::MoneyOverflow)?; }
    let signed = if negative { magnitude.checked_neg().ok_or(ContractError::MoneyOverflow)? } else { magnitude };
    i64::try_from(signed).map_err(|_| ContractError::MoneyOverflow)
}

/// SQLite WAL rolling checksum, matching the Python oracle and SQLite's WAL
/// checksum algorithm over an even number of 32-bit words.
pub fn wal_checksum(data: &[u8], order: WalByteOrder, seed: (u32, u32)) -> Result<(u32, u32), ContractError> {
    if data.len() % 8 != 0 { return Err(ContractError::WalAlignment); }
    let (mut s1, mut s2) = seed;
    for pair in data.chunks_exact(8) {
        let a = [pair[0], pair[1], pair[2], pair[3]];
        let b = [pair[4], pair[5], pair[6], pair[7]];
        let w1 = match order { WalByteOrder::Little => u32::from_le_bytes(a), WalByteOrder::Big => u32::from_be_bytes(a) };
        let w2 = match order { WalByteOrder::Little => u32::from_le_bytes(b), WalByteOrder::Big => u32::from_be_bytes(b) };
        s1 = s1.wrapping_add(w1).wrapping_add(s2);
        s2 = s2.wrapping_add(w2).wrapping_add(s1);
    }
    Ok((s1, s2))
}

/// Comparison helper for host-owned destinations. Windows is case-insensitive;
/// separators are normalized before comparison. Real host code must canonicalize
/// absolute paths too before using this primitive as a final collision check.
pub fn normalize_path_for_compare(path: &str) -> String {
    path.replace('\\', "/").trim_end_matches('/').to_ascii_lowercase()
}

pub fn destination_collides(destination: &str, protected: &[&str]) -> bool {
    let d = normalize_path_for_compare(destination);
    protected.iter().any(|p| normalize_path_for_compare(p) == d)
}
