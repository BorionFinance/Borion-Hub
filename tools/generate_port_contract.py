#!/usr/bin/env python3
from __future__ import annotations
import argparse
import copy
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.borion_core import (
    BorionDatabase, SCHEMA_VERSION, SYNCABLE_COLLECTION_PATHS,
    IPC_FIXED_COMMANDS, IPC_ENTITY_COMMANDS,
    build_legacy_import_preview, build_reference_integrity_report,
    canonical_json, collection_inventory, detect_legacy_json_format,
    money_to_cents, sha256_bytes, dispatch_desktop_command, strict_json_loads,
    assert_archive_destination_safe, _wal_checksum_bytes,
)
from tests.test_core import sample_backup

DEFAULT_OUT = ROOT / "port-contract" / "core-v6-vectors.json"


def digest(value):
    return sha256_bytes(canonical_json(value).encode("utf-8"))


def canonical_case(name, value):
    raw = canonical_json(value)
    return {"name": name, "value": value, "expectedCanonical": raw, "sha256": sha256_bytes(raw.encode("utf-8"))}


def expected_error(fn):
    try:
        fn()
    except Exception as exc:
        return {"type": type(exc).__name__, "message": str(exc)}
    raise AssertionError("Expected operation to fail closed")


def path_get_local(root, path):
    cur = root
    for key in path:
        cur = cur[key]
    return cur


def response_shape(value):
    if isinstance(value, dict):
        return {"type": "object", "keys": sorted(str(k) for k in value.keys())}
    if isinstance(value, list):
        return {"type": "array", "length": len(value)}
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "boolean"}
    if isinstance(value, int):
        return {"type": "integer"}
    if isinstance(value, float):
        return {"type": "number"}
    return {"type": type(value).__name__}


def build_crud_transcript(root: Path):
    db = BorionDatabase(root / "crud.sqlite")
    try:
        db.import_legacy_backup(copy.deepcopy(sample_backup()))
        pid = "p1"
        families = []
        for family, path in sorted(IPC_ENTITY_COMMANDS.items()):
            base = copy.deepcopy(path_get_local(db.load_profile_data(pid), path)[0])
            entity_id = f"contract-{family}"
            base["id"] = entity_id

            before = db.get_profile_revision(pid)
            created = dispatch_desktop_command(db, f"desktop_{family}_create", {
                "profileId": pid, "item": base, "expectedRevision": before,
            })
            after_create = int(created["revision"])
            updated = dispatch_desktop_command(db, f"desktop_{family}_update", {
                "profileId": pid, "entityId": entity_id,
                "patch": {"__contractTouched": True}, "expectedRevision": after_create,
            })
            after_update = int(updated["revision"])
            deleted = dispatch_desktop_command(db, f"desktop_{family}_delete", {
                "profileId": pid, "entityId": entity_id, "expectedRevision": after_update,
            })
            after_delete = int(deleted["revision"])
            stale = expected_error(lambda fam=family, eid=entity_id, stale_rev=after_update: dispatch_desktop_command(
                db, f"desktop_{fam}_delete",
                {"profileId": pid, "entityId": eid, "expectedRevision": stale_rev},
            ))
            missing_current = dispatch_desktop_command(db, f"desktop_{family}_delete", {
                "profileId": pid, "entityId": entity_id, "expectedRevision": after_delete,
            })
            families.append({
                "family": family,
                "path": ".".join(path),
                "entityId": entity_id,
                "revisionBefore": before,
                "revisionAfterCreate": after_create,
                "revisionAfterUpdate": after_update,
                "revisionAfterDelete": after_delete,
                "createShape": response_shape(created),
                "updateShape": response_shape(updated),
                "deleteShape": response_shape(deleted),
                "staleDeleteErrorType": stale["type"],
                "missingAtCurrentRevisionDeleted": bool(missing_current["deleted"]),
                "revisionAfterMissingNoop": int(missing_current["revision"]),
            })
        return {
            "profileId": pid,
            "familyCount": len(families),
            "commandCount": len(families) * 3,
            "startRevision": 1,
            "endRevision": db.get_profile_revision(pid),
            "families": families,
            "payloadCanonicalSha256": digest(db.load_profile_data(pid)),
        }
    finally:
        db.close()


def build_fixed_command_transcript(root: Path):
    db = BorionDatabase(root / "fixed.sqlite")
    delete_dir = root / "profile-delete-backups"
    manual_dir = root / "manual-backups"
    try:
        db.import_legacy_backup(copy.deepcopy(sample_backup()))
        results = []

        def call(command, payload=None):
            result = dispatch_desktop_command(
                db, command, payload or {},
                profile_delete_backup_dir=delete_dir,
                manual_backup_dir=manual_dir,
            )
            results.append({"command": command, "shape": response_shape(result), "ok": True})
            return result

        call("desktop_load_account")
        call("desktop_health_check")
        call("desktop_audit_references", {"profileId": "p1"})
        call("desktop_save_profile", {
            "profileId": "p1", "data": db.load_profile_data("p1"),
            "expectedRevision": db.get_profile_revision("p1"),
        })
        call("desktop_save_profiles", {"profiles": db.list_profiles()})
        call("desktop_save_config", {"config": {"profileOrder": ["p2", "p1"], "contractV4": True}})
        call("desktop_create_profile", {
            "profile": {"id": "contract-profile", "name": "Contract"},
            "data": copy.deepcopy(sample_backup()["dataByProfile"]["p1"]),
        })
        call("desktop_delete_profile", {
            "profileId": "contract-profile",
            "expectedRevision": db.get_profile_revision("contract-profile"),
            "reason": "contract-v4",
        })
        deleted = call("desktop_list_deleted_profiles")
        tombstone = next(x for x in deleted["items"] if x["profileId"] == "contract-profile")
        call("desktop_restore_deleted_profile", {"tombstoneId": tombstone["tombstoneId"]})
        call("desktop_apply_compound", {
            "profileId": "p1",
            "operations": [{
                "action": "update", "path": "transacoes", "entityId": "tx1a",
                "patch": {"contractV4Compound": True},
            }],
            "kind": "contract-v4",
            "expectedRevision": db.get_profile_revision("p1"),
        })
        call("desktop_list_compound_operations", {"profileId": "p1", "limit": 10})
        call("desktop_create_backup", {"reason": "contract-v4"})

        return {
            "commandCount": len(results),
            "commands": results,
            "allFixedCommandsExercised": sorted(x["command"] for x in results) == sorted(IPC_FIXED_COMMANDS),
        }
    finally:
        db.close()


def build_schema_contract(root: Path):
    db = BorionDatabase(root / "schema.sqlite")
    try:
        rows = db.conn.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master "
            "WHERE type IN ('table','index') AND name NOT LIKE 'sqlite_%' ORDER BY type,name"
        ).fetchall()
        objects = [{"type": str(r[0]), "name": str(r[1]), "table": str(r[2]), "sql": str(r[3])} for r in rows]
        return {
            "objectCount": len(objects),
            "tableCount": sum(1 for x in objects if x["type"] == "table"),
            "indexCount": sum(1 for x in objects if x["type"] == "index"),
            "objects": objects,
            "canonicalSha256": digest(objects),
        }
    finally:
        db.close()


def build_wal_vectors():
    cases = [
        ("zeros-le", bytes.fromhex("0000000000000000"), "little", (0, 0)),
        ("small-le", bytes.fromhex("0100000002000000"), "little", (0, 0)),
        ("small-be", bytes.fromhex("0000000100000002"), "big", (0, 0)),
        ("seeded-le", bytes.fromhex("78563412f0debc9a1122334455667788"), "little", (0x10203040, 0x50607080)),
        ("seeded-be", bytes.fromhex("123456789abcdef00102030405060708"), "big", (0x01020304, 0x05060708)),
    ]
    return [{
        "name": name, "hex": data.hex(), "byteOrder": order,
        "seed": [seed[0], seed[1]], "expected": list(_wal_checksum_bytes(data, order, seed)),
    } for name, data, order, seed in cases]


def build_path_safety(root: Path):
    protected = root / "protected.sqlite"
    cases = []
    for name, destination, should_pass in [
        ("separate-backup", root / "backup.borion", True),
        ("database-self", protected, False),
        ("database-wal", Path(str(protected) + "-wal"), False),
        ("database-shm", Path(str(protected) + "-shm"), False),
    ]:
        error = None
        try:
            assert_archive_destination_safe(destination, [protected, Path(str(protected) + "-wal"), Path(str(protected) + "-shm")])
        except Exception as exc:
            error = type(exc).__name__
        cases.append({"name": name, "allowed": error is None, "errorType": error, "expectedAllowed": should_pass})
    return cases


def build_ipc_strictness(root: Path):
    db = BorionDatabase(root / "ipc-strictness.sqlite")
    manual = root / "strictness-backups"
    try:
        db.import_legacy_backup(copy.deepcopy(sample_backup()))
        rev = db.get_profile_revision("p1")
        cases = []

        def case(name, fn):
            err = expected_error(fn)
            cases.append({"name": name, "errorType": err["type"]})

        case("payload-empty-array", lambda: dispatch_desktop_command(db, "desktop_health_check", []))
        case("revision-string", lambda: dispatch_desktop_command(db, "desktop_transaction_delete", {"profileId":"p1","entityId":"tx1a","expectedRevision":str(rev)}))
        case("revision-bool", lambda: dispatch_desktop_command(db, "desktop_transaction_delete", {"profileId":"p1","entityId":"tx1a","expectedRevision":True}))
        case("revision-float", lambda: dispatch_desktop_command(db, "desktop_transaction_delete", {"profileId":"p1","entityId":"tx1a","expectedRevision":float(rev)}))
        case("revision-negative", lambda: dispatch_desktop_command(db, "desktop_transaction_delete", {"profileId":"p1","entityId":"tx1a","expectedRevision":-1}))
        case("profile-id-number", lambda: dispatch_desktop_command(db, "desktop_transaction_delete", {"profileId":1,"entityId":"tx1a","expectedRevision":rev}))
        case("entity-id-number", lambda: dispatch_desktop_command(db, "desktop_transaction_delete", {"profileId":"p1","entityId":123,"expectedRevision":rev}))
        case("limit-string", lambda: dispatch_desktop_command(db, "desktop_list_compound_operations", {"profileId":"p1","limit":"10"}))
        case("backup-reason-object", lambda: dispatch_desktop_command(db, "desktop_create_backup", {"reason":{"bad":True}}, manual_backup_dir=manual))
        case("duplicate-json-top", lambda: strict_json_loads('{"a":1,"a":2}', label="contract-json"))
        case("duplicate-json-nested", lambda: strict_json_loads('{"x":{"a":1,"a":2}}', label="contract-json"))
        case("invalid-utf8", lambda: strict_json_loads(b'{"x":"\xff"}', label="contract-json"))
        case("invalid-unicode-surrogate", lambda: strict_json_loads(r'{"x":"\ud800"}', label="contract-json"))
        case("numeric-overflow-to-nonfinite", lambda: strict_json_loads('{"x":1e10000}', label="contract-json"))
        case("excessive-nesting", lambda: strict_json_loads('[' * 140 + '0' + ']' * 140, label="contract-json"))
        return {
            "caseCount": len(cases),
            "cases": cases,
            "allErrorType": "ValidationError",
            "hostProtocol": {
                "lineDelimited": True,
                "newlineRequired": True,
                "duplicateObjectKeysRejected": True,
                "invalidUtf8NormalizedToValidationError": True,
                "invalidUnicodeSurrogatesRejected": True,
                "numericOverflowToNonFiniteRejected": True,
                "maximumValidatedNestingDepth": 128,
                "requestId": "non-negative JSON-safe integer or non-empty string <=128",
                "payloadMustBeObject": True,
                "topLevelKeys": ["command", "id", "payload"],
                "staleRequestIdReuseForbidden": True,
            },
        }
    finally:
        db.close()



def build_command_negative_transcript(root: Path):
    db = BorionDatabase(root / "command-negative.sqlite")
    manual = root / "negative-backups"
    try:
        db.import_legacy_backup(copy.deepcopy(sample_backup()))
        rev = db.get_profile_revision("p1")
        rows = []

        def add(name, command, payload, **kwargs):
            err = expected_error(lambda: dispatch_desktop_command(db, command, copy.deepcopy(payload), **kwargs))
            rows.append({
                "name": name, "command": command, "payload": payload,
                "errorType": err["type"],
            })

        add("revision-string", "desktop_transaction_delete", {"profileId":"p1","entityId":"tx1a","expectedRevision":str(rev)})
        add("revision-bool", "desktop_transaction_delete", {"profileId":"p1","entityId":"tx1a","expectedRevision":True})
        add("revision-float", "desktop_transaction_delete", {"profileId":"p1","entityId":"tx1a","expectedRevision":float(rev)})
        add("revision-negative", "desktop_transaction_delete", {"profileId":"p1","entityId":"tx1a","expectedRevision":-1})
        add("profile-id-number", "desktop_transaction_delete", {"profileId":1,"entityId":"tx1a","expectedRevision":rev})
        add("entity-id-number", "desktop_transaction_delete", {"profileId":"p1","entityId":123,"expectedRevision":rev})
        add("compound-limit-string", "desktop_list_compound_operations", {"profileId":"p1","limit":"10"})
        add("compound-limit-zero", "desktop_list_compound_operations", {"profileId":"p1","limit":0})
        add("compound-limit-over", "desktop_list_compound_operations", {"profileId":"p1","limit":501})
        add("backup-reason-object", "desktop_create_backup", {"reason":{"bad":True}}, manual_backup_dir=manual)
        add("backup-reason-overlong", "desktop_create_backup", {"reason":"x"*257}, manual_backup_dir=manual)
        add("save-config-array", "desktop_save_config", {"config":[]})
        add("save-profiles-object", "desktop_save_profiles", {"profiles":{}})
        add("audit-profile-number", "desktop_audit_references", {"profileId":123})
        add("create-item-missing", "desktop_transaction_create", {"profileId":"p1","expectedRevision":rev})
        add("update-patch-missing", "desktop_transaction_update", {"profileId":"p1","entityId":"tx1a","expectedRevision":rev})
        add("delete-revision-missing", "desktop_transaction_delete", {"profileId":"p1","entityId":"tx1a"})
        add("compound-empty", "desktop_apply_compound", {"profileId":"p1","operations":[],"expectedRevision":rev})
        add("create-profile-nonobject", "desktop_create_profile", {"profile":[]})
        add("restore-tombstone-missing", "desktop_restore_deleted_profile", {})
        if any(row["errorType"] != "ValidationError" for row in rows):
            raise AssertionError("Structured negative transcript unexpectedly contains a non-ValidationError")
        return {"caseCount": len(rows), "allErrorType": "ValidationError", "cases": rows}
    finally:
        db.close()

def build_vector():
    source = sample_backup()
    preview = build_legacy_import_preview(copy.deepcopy(source))
    canonical_cases = [
        canonical_case("key-order", {"z": 1, "a": 2, "m": {"b": 1, "a": 2}}),
        canonical_case("unicode-key-order", {"😀": "emoji", "ä": "diaeresis", "a": "ascii", "Á": "accent"}),
        canonical_case("unicode-values", {"pt": "São Paulo — café", "symbol": "R$", "emoji": "💰"}),
        canonical_case("nested-arrays", {"x": [3, {"b": False, "a": None}, [1, 2]], "zero": 0}),
        canonical_case("integer-boundaries", {"small": -1, "zero": 0, "large": 9007199254740991}),
        canonical_case("numeric-rendering", {"negzero": -0.0, "fraction": 0.125, "wholeFloat": 10.0, "tiny": 0.000001}),
    ]
    money_inputs = ["0", "0.0049", "0.005", "1.005", "2.675", "10.115", "123.45", "-1.005", "-10.115"]
    invalid_money = []
    for value in (True, "NaN", "Infinity", "-Infinity", "not-a-number"):
        err = expected_error(lambda v=value: money_to_cents(v))
        invalid_money.append({"input": value, "errorType": err["type"]})

    with tempfile.TemporaryDirectory(prefix="borion_port_contract_") as td:
        root = Path(td)
        db = BorionDatabase(root / "core.sqlite")
        try:
            db.import_legacy_backup(copy.deepcopy(source))
            before = db.load_profile_data("p1")
            rev = db.get_profile_revision("p1")
            result = db.apply_compound_operations("p1", [
                {"action":"update","path":"transacoes","entityId":"tx1a","patch":{"nome":"Contract Edited"}},
                {"action":"update","path":"contas","entityId":"acc1","patch":{"banco":"Contract Bank"}},
            ], kind="port_contract", expected_revision=rev)
            after = db.load_profile_data("p1")
            audit = db.list_compound_operations("p1", 1)[0]

            cas_before_sha = digest(after)
            cas_before_rev = db.get_profile_revision("p1")
            cas_error = expected_error(lambda: db.save_profile_data("p1", copy.deepcopy(after), expected_revision=rev))
            cas_after = db.load_profile_data("p1")

            drop = copy.deepcopy(after)
            drop["cheques"]["items"] = []
            guard_before_sha = digest(db.load_profile_data("p1"))
            guard_before_rev = db.get_profile_revision("p1")
            guard_error = expected_error(lambda: db.save_profile_data("p1", drop, expected_revision=guard_before_rev))
            guard_after_sha = digest(db.load_profile_data("p1"))

            clean_refs = build_reference_integrity_report(after)
            broken = copy.deepcopy(after)
            broken["transacoes"][0]["accountId"] = "missing-account-for-contract"
            broken_refs = build_reference_integrity_report(broken)

            families = {name: ".".join(path) for name, path in sorted(IPC_ENTITY_COMMANDS.items())}
            entity_commands = [f"desktop_{name}_{action}" for name in sorted(IPC_ENTITY_COMMANDS) for action in ("create", "update", "delete")]
            vector = {
                "contractVersion": 4,
                "prototypeSchemaVersion": SCHEMA_VERSION,
                "surface": {
                    "fixedCommands": list(IPC_FIXED_COMMANDS),
                    "fixedCommandCount": len(IPC_FIXED_COMMANDS),
                    "entityFamilies": families,
                    "entityFamilyCount": len(families),
                    "entityCommands": entity_commands,
                    "entityCommandCount": len(entity_commands),
                    "syncableCollectionPaths": [".".join(x) for x in SYNCABLE_COLLECTION_PATHS],
                    "syncableCollectionCount": len(SYNCABLE_COLLECTION_PATHS),
                    "webviewFilesystemPathAuthority": False,
                },
                "canonicalJson": {"vectors": canonical_cases, "rejectNonFiniteNumbers": True, "rejectDuplicateObjectKeys": True, "strictUtf8": True},
                "legacy": {
                    "format": detect_legacy_json_format(source),
                    "sourceCanonicalSha256": digest(source),
                    "previewCanonicalSha256": digest(preview),
                    "p1Inventory": collection_inventory(source["dataByProfile"]["p1"]),
                },
                "moneyToCents": {
                    "rounding": [{"input": value, "expected": money_to_cents(value)} for value in money_inputs],
                    "invalid": invalid_money,
                    "roundingMode": "decimal-ROUND_HALF_UP-to-2dp",
                },
                "compound": {
                    "revisionBefore": rev, "revisionAfter": result["revision"],
                    "beforeCanonicalSha256": digest(before), "afterCanonicalSha256": digest(after),
                    "resultBeforeSha256": result["beforeSha256"], "resultAfterSha256": result["afterSha256"],
                    "operationCount": result["operationCount"], "auditKind": audit["kind"],
                    "auditOperationCount": audit["operationCount"],
                    "afterTransactionName": after["transacoes"][0]["nome"], "afterAccountBank": after["contas"][0]["banco"],
                },
                "optimisticConcurrency": {
                    "staleExpectedRevision": rev, "currentRevision": cas_before_rev,
                    "errorType": cas_error["type"], "payloadShaBefore": cas_before_sha,
                    "payloadShaAfter": digest(cas_after), "revisionAfterFailure": db.get_profile_revision("p1"),
                },
                "dataGuard": {
                    "scenario": "zero-critical-cheques-without-new-tombstone", "errorType": guard_error["type"],
                    "payloadShaBefore": guard_before_sha, "payloadShaAfter": guard_after_sha,
                    "revisionBefore": guard_before_rev, "revisionAfter": db.get_profile_revision("p1"),
                },
                "referenceAudit": {
                    "cleanIssueCount": len(clean_refs.get("issues") or []), "cleanCanonicalSha256": digest(clean_refs),
                    "brokenIssueCount": len(broken_refs.get("issues") or []), "brokenCanonicalSha256": digest(broken_refs),
                    "brokenKinds": sorted({str(x.get("kind")) for x in (broken_refs.get("issues") or [])}),
                },
            }
        finally:
            db.close()

        vector["crudTranscript"] = build_crud_transcript(root)
        vector["fixedCommandTranscript"] = build_fixed_command_transcript(root)
        vector["sqliteSchema"] = build_schema_contract(root)
        vector["walChecksum"] = {"vectorCount": 5, "vectors": build_wal_vectors()}
        vector["pathSafety"] = {"cases": build_path_safety(root)}
        vector["ipcStrictness"] = build_ipc_strictness(root)
        vector["commandNegativeTranscript"] = build_command_negative_transcript(root)
        return vector


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate deterministic Borion native-port compatibility vectors")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    vector = build_vector()
    out = args.output.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(vector, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"WROTE {out} sha256={sha256_bytes(out.read_bytes())}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
