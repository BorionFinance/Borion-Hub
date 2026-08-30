#!/usr/bin/env python3
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
runtime = (ROOT / "native-tauri/src/runtime.rs").read_text(encoding="utf-8")
runtime_template = (ROOT / "tools/native_tauri_runtime.rs").read_text(encoding="utf-8")
backup = (ROOT / "native-tauri/src/backup.rs").read_text(encoding="utf-8")
backup_template = (ROOT / "tools/native_tauri_backup.rs").read_text(encoding="utf-8")
archive = (ROOT / "native-rust/src/archive.rs").read_text(encoding="utf-8")
archive_template = (ROOT / "tools/native_rust_templates/archive.rs").read_text(encoding="utf-8")
core = (ROOT / "native-rust/src/lib.rs").read_text(encoding="utf-8")
core_tests = (ROOT / "native-rust/tests/contract.rs").read_text(encoding="utf-8")

errors: list[str] = []
def need(text: str, needle: str, label: str) -> None:
    if needle not in text:
        errors.append(f"missing {label}: {needle}")
def forbid(text: str, needle: str, label: str) -> None:
    if needle in text:
        errors.append(f"forbidden {label}: {needle}")

if runtime != runtime_template:
    errors.append("generated runtime.rs differs from deterministic runtime template")
if backup != backup_template:
    errors.append("generated backup.rs differs from deterministic backup template")
if archive != archive_template:
    errors.append("generated archive.rs differs from deterministic archive template")

# Tauri v2 raw IPC must follow the current non-generic Request signature.
need(runtime, "fn parse_payload(request: Request)", "Tauri raw Request signature")
need(runtime, "request:Request)->Result<Response,String>", "Tauri dispatch raw Request signature")
forbid(runtime, "Request<'_>", "stale generic Tauri Request signature")
need(runtime, "sqlite_dispatcher_smokes_all_46_source_paths_and_profile_recovery", "future Cargo dispatcher smoke test")
need(runtime, "1 initial revision + 33 CRUD mutations", "all-entity-family CRUD smoke coverage")
need(runtime, "stale CAS must be rejected", "dispatcher stale-CAS smoke coverage")
need(runtime, '("operations".to_owned(), JsonValue::Array(vec![obj([', "dispatcher compound smoke has a non-empty operation")
need(runtime, '("path".to_owned(), s("tags"))', "dispatcher compound smoke uses a valid syncable path")
need(runtime, 'assert_eq!(compound.get("operationCount").and_then(JsonValue::as_u64_exact), Some(1))', "dispatcher compound smoke checks operation count")
need(runtime, 'assert_eq!(revision, 36)', "dispatcher compound smoke checks revision increment")
forbid(runtime, '("operations".to_owned(), JsonValue::Array(Vec::new()))', "empty compound dispatcher smoke")

# Fail closed before SQLite can silently ignore a damaged WAL tail.
need(runtime, "fn validate_existing_wal", "native WAL validator")
need(runtime, "wal_checksum(&header[..24]", "WAL header checksum")
need(runtime, "Existing WAL frame {} checksum mismatch", "WAL frame checksum")
init = runtime[runtime.index("pub fn initialize_state"):runtime.index("fn obj(")]
if not (init.find("validate_existing_wal(&db_path)?") < init.find("open_database(&db_path)?")):
    errors.append("initialize_state does not validate pre-existing WAL before opening SQLite")
need(runtime, "is newer than supported schema", "newer-schema downgrade guard")
need(runtime, "PRAGMA quick_check", "startup quick_check")
need(runtime, "PRAGMA foreign_key_check", "startup foreign_key_check")
need(runtime, "Profile/payload set mismatch", "startup profile/payload set guard")
need(runtime, "startup_derived_index_drift", "startup derived-index repair ledger")

# Financial/derived parity protections.
need(runtime, "const DERIVED_INDEX_FINGERPRINT_VERSION: u64 = 1", "derived index fingerprint version")
need(runtime, "fn derived_index_fingerprint", "derived index fingerprint computation")
need(runtime, "record_derived_fingerprint(conn,pid)?", "derived fingerprint recording during reindex")
need(runtime, "assert_derived_indexes_intact", "derived integrity assertion")
need(runtime, "fn money_fingerprint_pairs", "inventory money fingerprint")
need(runtime, "moneyFieldCount", "inventory money field count")
forbid(runtime, '("moneyFieldCount".to_owned(),n(0))', "hard-coded empty money inventory")
forbid(runtime, "money_to_cents(&v).ok()", "silently swallowed monetary parse failure")
need(runtime, "Invalid monetary value: boolean", "boolean money rejection")
need(runtime, "legacy_{prefix}_{index}", "Python-compatible legacy safe-id prefix")
need(runtime, '("field".to_owned(),s(&issue.field))', "reference issue-key canonical subset")
need(runtime, '("sourceId".to_owned(),s(&issue.source_id))', "reference issue-key sourceId")

# Whole-profile save must prove normalized coverage and recover the committed authority if post-commit validation fails.
need(runtime, "expected_normalized_object_count(&candidate)", "normalized object count proof")
need(runtime, "restore_profile_payload_preserve_revision", "post-commit canonical rollback")
need(runtime, "Post-commit validation failed and rollback recovery also failed", "catastrophic recovery error path")

# Compound parity and bounded mutation surface.
need(runtime, "fn normalized_compound_kind", "compound kind normalization")
need(runtime, ".chars().take(80)", "compound DB kind truncation")
need(runtime, "fn compound_path", "compound path string/array normalizer")
need(runtime, "COMPOUND_OPERATION_LIMIT", "compound operation bound")
need(runtime, "expected_normalized_object_count(&after)", "compound normalized count proof")

# .borion backup policy v2: derived-index proof + central directory/EOCD consistency.
need(backup, "assert_derived_indexes_intact(conn,true)?", "backup pre-snapshot derived-index proof")
need(backup, '("integrityPolicyVersion".to_owned(),n(2))', "backup integrity policy v2")
need(backup, "Backup does not meet derived-index integrity policy v2", "restore rejects weaker policy")
need(archive, "fn locate_eocd", "ZIP EOCD locator")
need(archive, "ZIP central directory offset/size mismatch", "ZIP central directory boundary guard")
need(archive, "ZIP central/local metadata mismatch", "ZIP central/local metadata parity")
need(archive, "ZIP EOCD missing or trailing bytes present", "ZIP trailing-byte rejection")


# V17 compiled contract-v4 test is bound to vectors regenerated by the Python oracle.
need(runtime, 'include_str!("../../port-contract/core-v6-vectors.json")', "compiled frozen contract vectors")
need(runtime, 'BORION_CONTRACT_V4_PASS:{command}', "compiled contract-v4 marker")
need(runtime, 'assert_crud_contract_v4(&vectors,family,"create",&created)', "CRUD create vector parity")
need(runtime, 'assert_crud_contract_v4(&vectors,family,"update",&updated)', "CRUD update vector parity")
need(runtime, 'assert_crud_contract_v4(&vectors,family,"delete",&deleted)', "CRUD delete vector parity")

# V16 compiled command evidence markers are emitted only by the future Cargo smoke after semantic assertions.
need(runtime, 'BORION_COMPILED_SMOKE_PASS:{command}', "compiled command smoke marker")
need(runtime, 'compiled_smoke_pass(&create_command)', "compiled CRUD-create marker")
need(runtime, 'compiled_smoke_pass(&update_command)', "compiled CRUD-update marker")
need(runtime, 'compiled_smoke_pass(&delete_command)', "compiled CRUD-delete marker")

# V15 parity hardening: keep concrete oracle mismatches fixed.
need(runtime, 'if raw.is_empty(){return Ok("ui_compound".to_owned());}', "explicit empty compound kind parity")
need(runtime, 'list_profiles(conn)?', "save_config profileOrder reconstruction source")
need(runtime, 'candidate.as_object_mut().ok_or_else(||integrity("Validated config object disappeared before save"))?.insert("profileOrder".to_owned(),order);', "save_config authoritative profileOrder preservation")
need(runtime, 'if json_truthy(p.get("cloud")){1}else{0}', "save_profiles Python JSON truthiness for cloud")
need(runtime, 'if json_truthy(profile.get("cloud")){1}else{0}', "profile Python JSON truthiness for cloud")
forbid(runtime, 'fn bool_field(', "obsolete bool-only legacy cloud helper")
need(archive, 'ZIP central directory contains unparsed bytes', "ZIP central directory full-consumption guard")
need(core_tests, 'zip_store_rejects_unparsed_bytes_inside_central_directory', "ZIP central-directory junk regression test")
need(runtime, 'oracle_parity_empty_compound_kind_is_ui_compound', "empty compound kind regression test")
need(runtime, 'preference_save_reconstructs_missing_profile_order_instead_of_erasing_it', "profileOrder reconstruction regression test")
need(runtime, 'profile_cloud_metadata_uses_python_json_truthiness', "cloud truthiness regression test")

# Core decimal/scientific handling must remain dependency-free and explicit.
need(core, "let exponent_pos = unsigned.find('e').or_else(|| unsigned.find('E'))", "money scientific notation parser")
need(core, "ROUND_HALF_UP", "money rounding contract comment")
forbid(core, "split_once(['e', 'E'])", "uncertain char-array Pattern usage")

if errors:
    print("FAIL — native Rust safety/parity source gate")
    for e in errors:
        print(" -", e)
    raise SystemExit(1)
print("OK — native Rust safety/parity source gate: WAL fail-closed, schema downgrade guard, strict money/inventory parity, derived-index fingerprints, post-commit rollback, compound bounds, and .borion policy-v2 central-directory verification are present in deterministic generated source; compilation remains a separate Cargo gate.")
