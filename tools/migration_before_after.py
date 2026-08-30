#!/usr/bin/env python3
from __future__ import annotations
import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from core.borion_core import (
    BorionDatabase, canonical_json, collection_inventory, compare_legacy_roundtrip,
    detect_legacy_json_format, load_legacy_backup_file, normalize_legacy_json,
    restore_borion_archive, sha256_bytes, sha256_file, validate_borion_archive,
)


def digest(value):
    return sha256_bytes(canonical_json(value).encode("utf-8"))


def aggregate_counts(normalized):
    totals = {}
    records = 0
    money_fields = 0
    for profile in normalized["profiles"]:
        data = normalized["dataByProfile"][str(profile["id"])]
        inv = collection_inventory(data)
        for key, info in inv.items():
            totals[key] = totals.get(key, 0) + int(info["count"])
            records += int(info["count"])
            money_fields += int(info["moneyFieldCount"])
    return dict(sorted(totals.items())), records, money_fields


def privacy_safe_errors(report):
    # compare_legacy_roundtrip deliberately reports hashes/count drift, not raw
    # financial values. Still narrow this further for handoff/report safety.
    safe = []
    for item in report.get("errors") or []:
        safe.append({
            "kind": str(item.get("kind") or "unknown"),
            "collection": item.get("collection"),
            "field": item.get("field"),
        })
    return safe


def run(input_path: Path):
    payload = load_legacy_backup_file(input_path)
    normalized, detected = normalize_legacy_json(payload)
    counts, record_count, money_field_count = aggregate_counts(normalized)
    source_authority = {
        "profiles": normalized["profiles"],
        "dataByProfile": normalized["dataByProfile"],
        "config": normalized.get("config") or {},
        "__syncMeta640": normalized.get("__syncMeta640") or {},
    }
    source_authority_sha = digest(source_authority)

    with tempfile.TemporaryDirectory(prefix="borion_before_after_") as td:
        root = Path(td)
        db1_path = root / "imported.sqlite"
        db1 = BorionDatabase(db1_path)
        try:
            db1.import_legacy_json(payload)
            export1 = db1.export_legacy_snapshot()
            compare1 = compare_legacy_roundtrip(payload, export1)
            snap1 = db1.load_account_snapshot()
            snap1_sha = digest(snap1)
            archive = root / "migration-proof.borion"
            db1.create_borion_backup(archive, backup_type="migration-proof")
            manifest = validate_borion_archive(archive)
        finally:
            db1.close()

        restored_path = root / "restored.sqlite"
        restore_borion_archive(archive, restored_path)
        db2 = BorionDatabase(restored_path)
        try:
            export2 = db2.export_legacy_snapshot()
            compare2 = compare_legacy_roundtrip(payload, export2)
            snap2 = db2.load_account_snapshot()
            snap2_sha = digest(snap2)
            health = db2.health_report()
        finally:
            db2.close()

    ok = bool(compare1.get("ok") and compare2.get("ok") and snap1_sha == snap2_sha and health.get("ok"))
    return {
        "ok": ok,
        "reportVersion": 1,
        "source": {
            "fileSha256": sha256_file(input_path),
            "detectedFormat": detected.get("format"),
            "detectedVersion": detected.get("version"),
            "profileCount": len(normalized["profiles"]),
            "syncableRecordCount": record_count,
            "moneyFieldCount": money_field_count,
            "collectionCounts": counts,
            "authorityCanonicalSha256": source_authority_sha,
        },
        "sqliteImportExport": {
            "roundtripOk": bool(compare1.get("ok")),
            "errorSummary": privacy_safe_errors(compare1),
            "accountSnapshotSha256": snap1_sha,
        },
        "borionBackupRestore": {
            "formatVersion": manifest.get("formatVersion"),
            "schemaVersion": manifest.get("schemaVersion"),
            "integrityPolicyVersion": manifest.get("integrityPolicyVersion"),
            "databaseSha256": manifest.get("database", {}).get("sha256"),
            "roundtripOk": bool(compare2.get("ok")),
            "errorSummary": privacy_safe_errors(compare2),
            "restoredAccountSnapshotSha256": snap2_sha,
            "snapshotExactMatch": snap1_sha == snap2_sha,
            "healthOk": bool(health.get("ok")),
        },
        "privacy": {
            "rawFinancialValuesIncluded": False,
            "profileNamesIncluded": False,
            "rawPayloadIncluded": False,
        },
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="Borion migration BEFORE==AFTER proof harness")
    p.add_argument("input", type=Path)
    p.add_argument("--report", type=Path)
    args = p.parse_args(argv)
    report = run(args.input.resolve())
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0 if report["ok"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
