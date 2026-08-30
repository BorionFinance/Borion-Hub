#!/usr/bin/env python3
from __future__ import annotations
import copy
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from core.borion_core import (
    BorionDatabase, IPC_ENTITY_COMMANDS, ConflictError, canonical_json,
    dispatch_desktop_command, restore_borion_archive, validate_borion_archive,
    sha256_bytes,
)
from tests.test_core import sample_backup


def get_path(root, path):
    cur = root
    for key in path: cur = cur[key]
    return cur


def snapshot_digest(db: BorionDatabase):
    snap = db.load_account_snapshot()
    return sha256_bytes(canonical_json(snap).encode("utf-8")), snap


def main():
    with tempfile.TemporaryDirectory(prefix="borion_long_horizon_") as td:
        root = Path(td)
        current_path = root / "borion-0.sqlite"
        db = BorionDatabase(current_path)
        db.import_legacy_backup(copy.deepcopy(sample_backup()))
        fixture = sample_backup()["dataByProfile"]["p1"]
        families = sorted(IPC_ENTITY_COMMANDS.items())
        state = {name: {"generation": 0, "entityId": None} for name, _ in families}
        stale_points = {37 * i for i in range(1, 25)}  # 24 deterministic stale attempts, last=888
        reopen_points = {101, 202, 303, 404, 505, 606, 707}
        restore_points = {180, 360, 540, 720}
        stale_blocked = 0; reopen_count = 0; restore_count = 0

        try:
            for mutation in range(1, 901):
                family, path = families[(mutation - 1) % len(families)]
                group = (mutation - 1) // len(families)
                phase = group % 3  # create, update, delete per family
                st = state[family]
                rev_before = db.get_profile_revision("p1")

                if phase == 0:
                    st["generation"] += 1
                    entity_id = f"stress-{family}-{st['generation']}"
                    item = copy.deepcopy(get_path(fixture, path)[0])
                    item["id"] = entity_id
                    result = dispatch_desktop_command(db, f"desktop_{family}_create", {
                        "profileId":"p1", "item":item, "expectedRevision":rev_before,
                    })
                    st["entityId"] = entity_id
                elif phase == 1:
                    entity_id = st["entityId"]
                    assert entity_id
                    result = dispatch_desktop_command(db, f"desktop_{family}_update", {
                        "profileId":"p1", "entityId":entity_id,
                        "patch":{"stressTouch":mutation}, "expectedRevision":rev_before,
                    })
                else:
                    entity_id = st["entityId"]
                    assert entity_id
                    result = dispatch_desktop_command(db, f"desktop_{family}_delete", {
                        "profileId":"p1", "entityId":entity_id, "expectedRevision":rev_before,
                    })
                    st["entityId"] = None

                rev_after = int(result["revision"])
                assert rev_after == rev_before + 1, (mutation, family, rev_before, rev_after)

                if mutation in stale_points:
                    stale_id = entity_id
                    try:
                        dispatch_desktop_command(db, f"desktop_{family}_delete", {
                            "profileId":"p1", "entityId":stale_id, "expectedRevision":rev_before,
                        })
                    except ConflictError:
                        stale_blocked += 1
                    else:
                        raise AssertionError(f"stale CAS unexpectedly accepted at mutation {mutation}")
                    assert db.get_profile_revision("p1") == rev_after

                if mutation in reopen_points:
                    before_hash, _ = snapshot_digest(db)
                    db.close()
                    db = BorionDatabase(current_path)
                    after_hash, _ = snapshot_digest(db)
                    assert before_hash == after_hash, f"reopen drift at {mutation}"
                    reopen_count += 1

                if mutation in restore_points:
                    before_hash, before_snapshot = snapshot_digest(db)
                    archive = root / f"stress-{mutation}.borion"
                    db.create_borion_backup(archive, backup_type="stress")
                    manifest = validate_borion_archive(archive)
                    assert manifest["schemaVersion"] == 6
                    db.close()
                    restored_path = root / f"borion-restored-{mutation}.sqlite"
                    restore_borion_archive(archive, restored_path)
                    current_path = restored_path
                    db = BorionDatabase(current_path)
                    after_hash, after_snapshot = snapshot_digest(db)
                    assert before_hash == after_hash, f"backup/restore payload drift at {mutation}"
                    assert before_snapshot["__desktopMeta"]["profileRevisions"] == after_snapshot["__desktopMeta"]["profileRevisions"]
                    restore_count += 1

            final_revision = db.get_profile_revision("p1")
            assert final_revision == 901, final_revision
            assert stale_blocked == 24
            assert reopen_count == 7
            assert restore_count == 4
            health = db.health_report()
            assert health["ok"] is True
            assert (health.get("derivedIndexIntegrity") or {}).get("ok") is True
            final_hash, _ = snapshot_digest(db)
            summary = {
                "mutations": 900,
                "staleCasBlocked": stale_blocked,
                "explicitReopens": reopen_count,
                "backupRestoreCycles": restore_count,
                "finalP1Revision": final_revision,
                "finalSnapshotSha256": final_hash,
                "healthOk": True,
                "derivedIndexIntegrityOk": True,
            }
            print("OK — long-horizon stress: " + json.dumps(summary, sort_keys=True))
        finally:
            db.close()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
