import copy
import json
import os
import sqlite3
import subprocess
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

from core.borion_core import (
    BorionDatabase, ValidationError, ConflictError, IntegrityError, SCHEMA_VERSION,
    canonical_json, validate_borion_archive, restore_borion_archive,
    SYNCABLE_COLLECTION_PATHS, collection_path_key, collection_inventory, sha256_bytes,
    load_legacy_backup_archive, import_legacy_backup_archive, dispatch_desktop_command,
    build_reference_integrity_report, detect_legacy_json_format, normalize_legacy_json,
    build_legacy_import_preview, compare_legacy_roundtrip,
    create_borion_archive_from_sqlite, rotate_managed_backups,
    rar_import_capability, load_legacy_rar_archive, load_legacy_backup_file,
    preview_legacy_backup_file, import_legacy_backup_file, money_to_cents,
    validate_existing_wal_structure, strict_json_loads,
)


def make_rar4_store(entries):
    """Build a tiny, standards-valid RAR4 archive using method 0 (Store).

    This keeps RAR tests self-contained: no `rar`/`7z` executable is required to
    manufacture the fixture, and rarfile/libarchive parse the same real headers.
    `entries` is an iterable of `(name, bytes, optional_crc_override)` tuples.
    """
    def block(block_type, flags, body=b""):
        header_size = 7 + len(body)
        rest = struct.pack("<BHH", block_type, flags, header_size) + body
        return struct.pack("<H", zlib.crc32(rest) & 0xFFFF) + rest

    out = bytearray(b"Rar!\x1a\x07\x00")
    out += block(0x73, 0, struct.pack("<HI", 0, 0))  # MAIN_HEAD
    for entry in entries:
        if len(entry) == 2:
            name, data = entry
            crc_override = None
        else:
            name, data, crc_override = entry
        name_bytes = str(name).encode("utf-8")
        data = bytes(data)
        data_crc = zlib.crc32(data) & 0xFFFFFFFF if crc_override is None else int(crc_override) & 0xFFFFFFFF
        fixed = struct.pack(
            "<LLBLLBBHL",
            len(data), len(data), 2, data_crc, 0, 20, 0x30, len(name_bytes), 0x20,
        )
        flags = 0x8000 | 0x0200  # LONG_BLOCK + UTF-8/UNICODE filename flag
        out += block(0x74, flags, fixed + name_bytes)  # FILE_HEAD
        out += data
    out += block(0x7B, 0, b"")  # ENDARC_HEAD
    return bytes(out)


def make_rar5_store(entries):
    """Build a tiny, standards-valid RAR5 archive using method 0 (Store).

    Header CRC32, variable-length integers, file CRC32 and RAR5 block layout are
    real. This proves RAR5 parsing without disguising a ZIP as RAR.
    """
    def vint(value):
        value = int(value)
        out = bytearray()
        while True:
            byte = value & 0x7F
            value >>= 7
            if value:
                out.append(byte | 0x80)
            else:
                out.append(byte)
                return bytes(out)

    def block(block_type, flags, specific=b"", data=b""):
        common = vint(block_type) + vint(flags)
        if flags & 0x02:  # RAR5_BLOCK_FLAG_DATA_AREA
            common += vint(len(data))
        body = common + specific
        header_len = vint(len(body))
        crc_input = header_len + body
        return struct.pack("<I", zlib.crc32(crc_input) & 0xFFFFFFFF) + crc_input + data

    out = bytearray(b"Rar!\x1a\x07\x01\x00")
    out += block(1, 0, vint(0))  # MAIN, main_flags=0
    for entry in entries:
        if len(entry) == 2:
            name, data = entry
            crc_override = None
        else:
            name, data, crc_override = entry
        data = bytes(data)
        name_bytes = str(name).encode("utf-8")
        data_crc = zlib.crc32(data) & 0xFFFFFFFF if crc_override is None else int(crc_override) & 0xFFFFFFFF
        # file_flags=HAS_CRC32, unpacked size, Windows attrs, CRC32,
        # compression flags method=0(Store), host_os=Windows, vstr filename.
        specific = (
            vint(0x04) + vint(len(data)) + vint(0x20) + struct.pack("<I", data_crc)
            + vint(0) + vint(0) + vint(len(name_bytes)) + name_bytes
        )
        out += block(2, 0x02, specific, data)  # FILE + DATA_AREA
    out += block(5, 0, vint(0))  # ENDARC, flags=0
    return bytes(out)


def sample_profile_data(seed: int = 1):
    return {
        "categorias": {"receita":["Salário","Outro"],"fixa":["Moradia","Outro"],"variavel":["Mercado","Outro"]},
        "categoryColors": {"receita":{},"fixa":{},"variavel":{}},
        "investirPlanejado": {"2026-08": 500},
        "transacoes": [
            {"id":f"tx{seed}a","tipo":"receita","nome":"Salário","data":"2026-08-05","categoria":"Salário","valor":4000.10,"accountId":f"acc{seed}","formaPagamento":"Pix","tagIds":[f"tag{seed}"]},
            {"id":f"tx{seed}b","tipo":"variavel","nome":"Mercado","data":"2026-08-07","categoria":"Mercado","valor":123.45,"accountId":f"acc{seed}","formaPagamento":"Débito"},
        ],
        "tags": [{"id":f"tag{seed}","name":"Trabalho","archived":False,"customField":"keep-me"}],
        "refunds": [{"id":f"refund{seed}","transactionId":f"tx{seed}b","mode":"account","amount":10.11}],
        "fixas": [{"id":f"fixed{seed}","nome":"Internet","categoria":"Contas Fixas","valor":99.90}],
        "fixaPagamentos": [{"id":f"fp{seed}","fixaId":f"fixed{seed}","ym":"2026-08","pago":True}],
        "estornos": [{"id":f"est{seed}","valor":5.5}],
        "liquidez": [{"id":f"liq{seed}","nome":"Caixa","valor":100}],
        "bens": [{"id":f"asset{seed}","nome":"Carro","valor":50000}],
        "investimentos": {"emCaixa":[{"id":f"ic{seed}","valor":1000}],"ativos":[{"id":f"ia{seed}","valor":2500}]},
        "moedasEstrangeiras": {
            "positions":[{"id":f"fx{seed}","currency":"USD","amount":100,"currentRate":5.4}],
            "moves":[{"id":f"fxmove{seed}","positionId":f"fx{seed}","type":"buy","date":"2026-08-08","foreignAmount":25,"brlAmount":135}],
            "rateHistory":[{"id":f"fxrate{seed}","positionId":f"fx{seed}","date":"2026-08-08","rate":5.4}],
        },
        "contas": [{"id":f"acc{seed}","nome":"Nubank","banco":"Nubank","saldo":3876.65}],
        "cartoes": [{"id":f"card{seed}","nome":"Cartão","banco":"Nubank","limite":10000,"parcelas":[{"id":f"parc{seed}","descricao":"Compra","valor":250.25}]}],
        "boletos": [{"id":f"bill{seed}","descricao":"Boleto","valor":80}],
        "transferencias": [{"id":f"tr{seed}","valor":75}],
        "agenda": [{"id":f"agenda{seed}","data":"2026-09-01","titulo":"IPTU","pago":False}],
        "metas": [{"id":f"goal{seed}","nome":"Casa","valor":280000}],
        "notificacoes": [{"id":f"notif{seed}","lembreteId":f"agenda{seed}","lida":False}],
        "notes": {"items":[{"id":f"note{seed}","title":"Nota","content":"conteúdo","createdAt":1,"updatedAt":2}],"activeId":f"note{seed}"},
        "chartsStudio": {"version":1,"charts":[{"id":f"chart{seed}","titulo":"Fluxo"}]},
        "patrimonioHistorico": {"2026-08": 55000},
        "cheques": {"enabled":True,"items":[{"id":f"check{seed}","valor":300}]},
        "modules": {"reserves":True,"imports":True,"investments":True,"agenda":True,"notes":True,"patrimony":True,"charts":True,"planejamento":True},
        "dashboard": {"widgets":["fluxoMensal"]},
        "reservas": {"enabled":True,"boxes":[{"id":f"box{seed}","nome":"Casa","saldo":5000.55}],"moves":[{"id":f"move{seed}","boxId":f"box{seed}","data":"2026-08-10","valor":500.55}],"monthlyReports":[{"id":f"report{seed}","ym":"2026-08","total":5000.55}]},
        "assinaturas": [{"id":f"sub{seed}","nome":"Streaming","valor":39.9}],
        "assinaturaCobrancas": [{"id":f"charge{seed}","assinaturaId":f"sub{seed}","ym":"2026-08"}],
        "accountMigrationReview": [{"id":f"review{seed}","kind":"legacy"}],
        "migrationBackups": [{"id":f"migbak{seed}","at":1}],
        "importPreferences": {"reserveMappings":{},"merchantRules":{"loja":"Mercado"}},
        "importBatches": [{"id":f"batch{seed}","count":2}],
        "uiPreferences": {"reserveViewMode":"columns","customUiSetting":"keep-this"},
        "unknownFutureModule": {"v":99,"nested":[1,2,{"x":"must survive"}]},
    }


def sample_backup():
    p1 = {"id":"p1","name":"Pedro","email":"","cloud":False,"createdAt":"2026-01-01","customProfileField":"survive"}
    p2 = {"id":"p2","name":"Amanda","email":"","cloud":False,"createdAt":"2026-01-02"}
    return {
        "type":"borion-account-backup",
        "backupSchema":5352,
        "app":"Borion Finance",
        "appVersion":"7.12.6",
        "backupType":"manual",
        "reason":"fixture",
        "source":"unit_test",
        "exportedAt":"2026-08-27T13:00:00.000Z",
        "account":{"userId":None,"email":""},
        "config":{"profileOrder":["p2","p1"],"customConfig":"keep"},
        "__syncMeta640":{"schemaVersion":6401,"profileTombstones":{},"accountEverHadProfiles":True,"profileCountHighWater":2},
        "profileCount":2,
        "profiles":[p1,p2],
        "dataByProfile":{"p1":sample_profile_data(1),"p2":sample_profile_data(2)},
        "integrity":{"sha256":"legacy-value","profileIds":["p1","p2"],"dataProfileIds":["p1","p2"]},
    }


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="borion_test_")
        self.root = Path(self.td.name)
        self.db_path = self.root / "borion.sqlite"
        self.db = BorionDatabase(self.db_path)

    def tearDown(self):
        self.db.close()
        self.td.cleanup()

    def test_lossless_roundtrip_legacy_7126_shape(self):
        src = sample_backup()
        report = self.db.import_legacy_backup(copy.deepcopy(src))
        self.assertEqual(report.profiles, 2)
        self.assertEqual(report.transactions, 4)
        out = self.db.export_legacy_snapshot()
        self.assertEqual(canonical_json(out["profiles"]), canonical_json(src["profiles"]))
        self.assertEqual(canonical_json(out["dataByProfile"]), canonical_json(src["dataByProfile"]))
        self.assertEqual(canonical_json(out["config"]), canonical_json(src["config"]))
        self.assertEqual(canonical_json(out["__syncMeta640"]), canonical_json(src["__syncMeta640"]))
        self.assertEqual(self.db.integrity_check(), "ok")

    def test_all_29_syncable_collections_are_indexed_and_lossless(self):
        src = sample_backup()
        report = self.db.import_legacy_backup(copy.deepcopy(src))
        expected_keys = {collection_path_key(path) for path in SYNCABLE_COLLECTION_PATHS}
        self.assertEqual(len(expected_keys), 29)
        self.assertEqual(set(report.collection_counts), expected_keys)
        # Fixture intentionally contains at least one entity in every syncable collection.
        self.assertTrue(all(report.collection_counts[k] > 0 for k in expected_keys))
        self.assertEqual(report.normalized_entities, sum(report.collection_counts.values()))
        db_counts = {r[0]: r[1] for r in self.db.conn.execute(
            "SELECT collection_path,COUNT(*) FROM normalized_entities GROUP BY collection_path"
        )}
        self.assertEqual(db_counts, report.collection_counts)
        # Every generic index row has a self-consistent raw SHA-256.
        for row in self.db.conn.execute("SELECT raw_json,raw_sha256 FROM normalized_entities"):
            self.assertEqual(sha256_bytes(row[0].encode("utf-8")), row[1])
        out = self.db.export_legacy_snapshot()
        for pid in ("p1", "p2"):
            self.assertEqual(collection_inventory(src["dataByProfile"][pid]), collection_inventory(out["dataByProfile"][pid]))

    def test_failure_injection_rolls_back_entire_account_import(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.export_legacy_snapshot()["dataByProfile"])
        replacement = sample_backup()
        replacement["dataByProfile"]["p1"]["transacoes"][0]["nome"] = "MUST-NOT-COMMIT"
        def inject(point):
            if point == "after_profile:p1":
                raise RuntimeError("simulated process failure")
        with self.assertRaises(RuntimeError):
            self.db.import_legacy_backup(replacement, failure_injector=inject)
        after = canonical_json(self.db.export_legacy_snapshot()["dataByProfile"])
        self.assertEqual(before, after)
        self.assertEqual(self.db.integrity_check(), "ok")

    def test_legacy_export_recomputes_integrity_and_snapshot_checksums(self):
        src = sample_backup()
        src["snapshotId"] = "snapshot_fixture"
        src["snapshotChecksum"] = "stale"
        src["integrity"]["snapshotSha256"] = "stale"
        self.db.import_legacy_backup(src)
        self.db.update_transaction("p1", "tx1b", {"valor": 321.09})
        out = self.db.export_legacy_snapshot()
        compact = {
            "profiles": out["profiles"], "dataByProfile": out["dataByProfile"],
            "config": out["config"], "__syncMeta640": out["__syncMeta640"],
        }
        self.assertEqual(out["integrity"]["sha256"], sha256_bytes(canonical_json(compact).encode("utf-8")))
        canonical = copy.deepcopy(out)
        canonical.pop("snapshotChecksum", None)
        canonical["integrity"].pop("snapshotSha256", None)
        expected_snapshot = sha256_bytes(canonical_json(canonical).encode("utf-8"))
        self.assertEqual(out["snapshotChecksum"], expected_snapshot)
        self.assertEqual(out["integrity"]["snapshotSha256"], expected_snapshot)

    def test_backup_write_failure_preserves_existing_destination(self):
        self.db.import_legacy_backup(sample_backup())
        destination = self.root / "existing.borion"
        destination.write_bytes(b"EXISTING-GOOD-FILE")
        original_snapshot = self.db.create_sqlite_snapshot
        def fail_snapshot(_destination):
            raise OSError("simulated disk failure")
        self.db.create_sqlite_snapshot = fail_snapshot
        try:
            with self.assertRaises(OSError):
                self.db.create_borion_backup(destination)
        finally:
            self.db.create_sqlite_snapshot = original_snapshot
        self.assertEqual(destination.read_bytes(), b"EXISTING-GOOD-FILE")

    def test_reject_invalid_import_without_destroying_current_database(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.export_legacy_snapshot()["dataByProfile"])
        bad = sample_backup(); del bad["dataByProfile"]["p2"]
        with self.assertRaises(ValidationError): self.db.import_legacy_backup(bad)
        after = canonical_json(self.db.export_legacy_snapshot()["dataByProfile"])
        self.assertEqual(before, after)

    def test_ipc_load_and_save_profile_contract(self):
        self.db.import_legacy_backup(sample_backup())
        boot = self.db.load_account_snapshot()
        self.assertEqual([p["id"] for p in boot["profiles"]], ["p1", "p2"])
        self.assertIn("p1", boot["dataByProfile"])
        changed = copy.deepcopy(boot["dataByProfile"]["p1"])
        changed["metas"].append({"id":"goal-extra","nome":"Reserva","valor":12345.67})
        changed["reservas"]["moves"].append({"id":"move-extra","boxId":"box1","data":"2026-08-20","valor":42.10})
        result = self.db.save_profile_data("p1", changed)
        self.assertGreater(result["normalizedEntities"], 0)
        self.assertEqual(self.db.load_profile_data("p1")["metas"][-1]["valor"], 12345.67)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM normalized_entities WHERE profile_id='p1' AND collection_path='metas'").fetchone()[0], 2)

    def test_ipc_save_profile_failure_rolls_back_payload_and_indexes(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.load_profile_data("p1"))
        changed = self.db.load_profile_data("p1")
        changed["boletos"].append({"id":"bill-fail","valor":999})
        def inject(point):
            if point == "after_reindex":
                raise RuntimeError("simulated save failure")
        with self.assertRaises(RuntimeError):
            self.db.save_profile_data("p1", changed, failure_injector=inject)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM normalized_entities WHERE id='bill-fail'").fetchone()[0], 0)

    def test_ipc_save_profiles_never_deletes_omitted_profile(self):
        self.db.import_legacy_backup(sample_backup())
        p1 = copy.deepcopy(self.db.list_profiles()[0]); p1["name"] = "Pedro Desktop"
        result = self.db.save_profiles([p1])
        self.assertEqual(result["saved"], 1)
        self.assertEqual(result["preservedDatabaseProfiles"], 2)
        ids = {p["id"] for p in self.db.list_profiles()}
        self.assertEqual(ids, {"p1", "p2"})
        self.assertEqual(self.db.load_profile_data("p2")["transacoes"][0]["id"], "tx2a")

    def test_crud_transaction_updates_index_and_lossless_payload(self):
        self.db.import_legacy_backup(sample_backup())
        created = self.db.create_transaction("p1", {"tipo":"variavel","nome":"Teste","data":"2026-08-27","categoria":"Outro","valor":0.1 + 0.2})
        row = self.db.conn.execute("SELECT value_cents FROM transactions WHERE profile_id='p1' AND id=?", (created["id"],)).fetchone()
        self.assertEqual(row[0], 30)
        self.db.update_transaction("p1", created["id"], {"valor":12.34,"nome":"Atualizado"})
        row = self.db.conn.execute("SELECT value_cents FROM transactions WHERE profile_id='p1' AND id=?", (created["id"],)).fetchone()
        self.assertEqual(row[0], 1234)
        self.assertTrue(self.db.delete_transaction("p1", created["id"]))
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM transactions WHERE profile_id='p1' AND id=?", (created["id"],)).fetchone()[0], 0)
        self.assertFalse(any(str(x.get("id")) == created["id"] for x in self.db.load_profile_data("p1")["transacoes"]))

    def test_create_and_validate_borion_backup(self):
        self.db.import_legacy_backup(sample_backup())
        archive = self.root / "backup.borion"
        self.db.create_borion_backup(archive)
        manifest = validate_borion_archive(archive)
        self.assertEqual(manifest["formatVersion"], 1)
        self.assertEqual(manifest["schemaVersion"], SCHEMA_VERSION)
        self.assertEqual(len(manifest["recordCounts"]["byCollection"]), 29)
        self.assertEqual(manifest["recordCounts"]["normalizedEntities"], sum(manifest["recordCounts"]["byCollection"].values()))
        restored = self.root / "restored.sqlite"
        restore_borion_archive(archive, restored)
        c = sqlite3.connect(restored)
        try:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(c.execute("SELECT COUNT(*) FROM profiles").fetchone()[0], 2)
        finally: c.close()

    def test_tampered_borion_is_blocked(self):
        self.db.import_legacy_backup(sample_backup())
        good = self.root / "good.borion"; bad = self.root / "bad.borion"
        self.db.create_borion_backup(good)
        with zipfile.ZipFile(good, "r") as src, zipfile.ZipFile(bad, "w", compression=zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                data = src.read(info.filename)
                if info.filename == "database/borion.sqlite": data = data[:-1] + bytes([data[-1] ^ 1])
                dst.writestr(info.filename, data)
        with self.assertRaises(IntegrityError): validate_borion_archive(bad)

    def test_legacy_zip_is_recognized_by_content_not_filename(self):
        archive = self.root / "whatever.backup"
        payload = sample_backup()
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("readme.txt", "not financial data")
            z.writestr("folder/current.json", canonical_json(payload))
        loaded = load_legacy_backup_archive(archive)
        self.assertEqual(loaded["type"], "borion-account-backup")
        report = import_legacy_backup_archive(archive, self.db)
        self.assertEqual(report.profiles, 2)
        self.assertEqual(report.normalized_entities, sum(report.collection_counts.values()))

    def test_legacy_zip_rejects_ambiguous_multiple_backups(self):
        archive = self.root / "ambiguous.zip"
        a = sample_backup(); b = sample_backup()
        b["dataByProfile"]["p1"]["transacoes"][0]["valor"] = 999
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("current.json", canonical_json(a))
            z.writestr("backups/other.json", canonical_json(b))
        with self.assertRaises(ValidationError):
            load_legacy_backup_archive(archive)

    def test_legacy_zip_rejects_executable_and_nested_archive_content(self):
        for name in ("malware.exe", "nested.zip"):
            archive = self.root / (name.replace(".", "_") + ".zip")
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("current.json", canonical_json(sample_backup()))
                z.writestr(name, b"x")
            with self.assertRaises(ValidationError):
                load_legacy_backup_archive(archive)

    def test_restore_replace_failure_keeps_current_database_and_cleans_temp(self):
        self.db.import_legacy_backup(sample_backup())
        archive = self.root / "restore-source.borion"
        self.db.create_borion_backup(archive)
        self.db.create_transaction("p1", {"id":"must_survive_failed_restore","tipo":"variavel","data":"2026-08-27","valor":77})
        self.db.close()
        tmp = self.db_path.with_suffix(self.db_path.suffix + ".restore.tmp")
        with patch("core.borion_core.os.replace", side_effect=OSError("simulated replace failure")):
            with self.assertRaises(OSError):
                restore_borion_archive(archive, self.db_path, pre_restore_dir=self.root / "pre-restore-failure")
        c = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM transactions WHERE id='must_survive_failed_restore'").fetchone()[0], 1)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            c.close()
        self.assertFalse(tmp.exists())
        self.db = BorionDatabase(self.db_path)

    def test_zip_slip_is_blocked(self):
        evil = self.root / "evil.borion"
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr("../escape.txt", b"x")
            z.writestr("manifest.json", b"{}")
            z.writestr("database/borion.sqlite", b"x")
            z.writestr("integrity/hashes.json", b"{}")
        with self.assertRaises(ValidationError): validate_borion_archive(evil)

    def test_pre_restore_snapshot_is_created(self):
        self.db.import_legacy_backup(sample_backup())
        archive = self.root / "backup.borion"; self.db.create_borion_backup(archive)
        # Mutate current DB after the backup so pre-restore has a distinct state.
        self.db.create_transaction("p1", {"id":"after_backup","tipo":"variavel","nome":"Depois","data":"2026-08-27","valor":1})
        self.db.close()
        pre_dir = self.root / "pre"
        restore_borion_archive(archive, self.db_path, pre_restore_dir=pre_dir)
        pre_files = list(pre_dir.glob("*.borion"))
        self.assertEqual(len(pre_files), 1)
        validate_borion_archive(pre_files[0])
        old_state = self.root / "pre-restore-state.sqlite"
        restore_borion_archive(pre_files[0], old_state)
        c = sqlite3.connect(old_state)
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM transactions WHERE id='after_backup'").fetchone()[0], 1)
        finally: c.close()
        self.db = BorionDatabase(self.db_path)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM transactions WHERE id='after_backup'").fetchone()[0], 0)

    def test_generic_crud_covers_critical_direct_and_nested_modules_with_tombstones(self):
        self.db.import_legacy_backup(sample_backup())
        cases = [
            (("contas",), {"id":"acc-new","nome":"Itaú","saldo":10.25}),
            (("cartoes",), {"id":"card-new","nome":"Visa","limite":5000}),
            (("fixas",), {"id":"fixed-new","nome":"Energia","valor":250}),
            (("boletos",), {"id":"bill-new","descricao":"Teste","valor":80}),
            (("transferencias",), {"id":"transfer-new","valor":75}),
            (("metas",), {"id":"goal-new","nome":"Casa","valor":1000}),
            (("assinaturas",), {"id":"sub-new","nome":"Streaming","valor":39.9}),
            (("reservas","boxes"), {"id":"box-new","nome":"Reserva","saldo":100}),
            (("reservas","moves"), {"id":"move-new","boxId":"box1","data":"2026-08-27","valor":10}),
            (("cheques","items"), {"id":"check-new","valor":300}),
        ]
        for path, item in cases:
            created = self.db.create_entity("p1", path, item, id_prefix="test")
            self.assertEqual(created["id"], item["id"])
            updated = self.db.update_entity("p1", path, item["id"], {"desktopEdited": True})
            self.assertTrue(updated["desktopEdited"])
            self.assertTrue(self.db.delete_entity("p1", path, item["id"]))
            key = collection_path_key(path)
            self.assertEqual(self.db.conn.execute(
                "SELECT COUNT(*) FROM entity_tombstones WHERE profile_id='p1' AND collection_path=? AND entity_id=?",
                (key, item["id"]),
            ).fetchone()[0], 1)
            self.assertEqual(self.db.conn.execute(
                "SELECT COUNT(*) FROM normalized_entities WHERE profile_id='p1' AND collection_path=? AND id=?",
                (key, item["id"]),
            ).fetchone()[0], 0)
        self.assertEqual(self.db.integrity_check(), "ok")

    def test_entity_delete_failure_rolls_back_tombstone_and_payload(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.load_profile_data("p1"))
        def inject(point):
            if point == "after_tombstone":
                raise RuntimeError("simulated delete interruption")
        with self.assertRaises(RuntimeError):
            self.db.delete_entity("p1", ("boletos",), "bill1", failure_injector=inject)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before)
        self.assertEqual(self.db.conn.execute(
            "SELECT COUNT(*) FROM entity_tombstones WHERE entity_id='bill1'"
        ).fetchone()[0], 0)

    def test_disk_full_during_entity_save_rolls_back_canonical_payload(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.load_profile_data("p1"))
        original = self.db._reindex_profile
        def fail_reindex(*_args, **_kwargs):
            raise sqlite3.OperationalError("database or disk is full")
        self.db._reindex_profile = fail_reindex
        try:
            with self.assertRaises(sqlite3.OperationalError):
                self.db.create_account("p1", {"id":"disk-full-account","nome":"Fail","saldo":1})
        finally:
            self.db._reindex_profile = original
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before)
        self.assertEqual(self.db.conn.execute(
            "SELECT COUNT(*) FROM accounts WHERE id='disk-full-account'"
        ).fetchone()[0], 0)

    def test_profile_create_and_delete_requires_valid_predelete_backup_and_tombstone(self):
        from functools import reduce
        self.db.import_legacy_backup(sample_backup())
        created = self.db.create_profile({"id":"p3","name":"Novo"})
        self.assertEqual(created["id"], "p3")
        p3_data = self.db.load_profile_data("p3")
        for path in SYNCABLE_COLLECTION_PATHS:
            self.assertIsInstance(reduce(lambda cur, k: cur[k], path, p3_data), list)
        backup_dir = self.root / "pre-delete"
        result = self.db.delete_profile("p3", backup_dir, reason="unit-test")
        self.assertTrue(result["deleted"])
        backup = Path(result["backup"])
        self.assertTrue(backup.exists())
        validate_borion_archive(backup)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM profiles WHERE id='p3'").fetchone()[0], 0)
        row = self.db.conn.execute(
            "SELECT payload_raw_json,payload_sha256,backup_path FROM profile_tombstones WHERE profile_id='p3'"
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(sha256_bytes(row[0].encode("utf-8")), row[1])
        self.assertEqual(row[2], str(backup))

    def test_profile_delete_backup_failure_preserves_profile_and_creates_no_tombstone(self):
        self.db.import_legacy_backup(sample_backup())
        original = self.db.create_borion_backup
        def fail_backup(*_args, **_kwargs):
            raise OSError("simulated backup disk failure")
        self.db.create_borion_backup = fail_backup
        try:
            with self.assertRaises(OSError):
                self.db.delete_profile("p2", self.root / "pre-delete")
        finally:
            self.db.create_borion_backup = original
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM profiles WHERE id='p2'").fetchone()[0], 1)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM profile_tombstones WHERE profile_id='p2'").fetchone()[0], 0)

    def test_profile_delete_transaction_failure_rolls_back_after_backup(self):
        self.db.import_legacy_backup(sample_backup())
        def inject(point):
            if point == "after_tombstone":
                raise RuntimeError("simulated delete failure")
        with self.assertRaises(RuntimeError):
            self.db.delete_profile("p2", self.root / "pre-delete", failure_injector=inject)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM profiles WHERE id='p2'").fetchone()[0], 1)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM profile_tombstones WHERE profile_id='p2'").fetchone()[0], 0)
        self.assertEqual(len(list((self.root / "pre-delete").glob("*.borion"))), 0)

    def test_legacy_import_after_profile_delete_does_not_silently_drop_reintroduced_profile(self):
        src = sample_backup()
        self.db.import_legacy_backup(copy.deepcopy(src))
        self.db.delete_profile("p2", self.root / "pre-delete")
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM profiles WHERE id='p2'").fetchone()[0], 0)
        self.db.import_legacy_backup(copy.deepcopy(src))
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM profiles WHERE id='p2'").fetchone()[0], 1)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM profile_tombstones WHERE profile_id='p2'").fetchone()[0], 1)
        self.assertEqual(self.db.load_profile_data("p2")["transacoes"][0]["id"], "tx2a")

    def test_newer_schema_is_rejected_fail_closed(self):
        self.db.close()
        raw = sqlite3.connect(self.db_path)
        raw.execute("INSERT INTO schema_migrations(version,applied_at) VALUES(999,0)")
        raw.commit(); raw.close()
        with self.assertRaises(ValidationError):
            BorionDatabase(self.db_path)
        self.db = BorionDatabase(self.root / "replacement.sqlite")

    def test_valid_crash_wal_is_recovered_on_open(self):
        self.db.import_legacy_backup(sample_backup())
        self.db.close()
        code = (
            "import sqlite3, os\n"
            f"p={str(self.db_path)!r}\n"
            "c=sqlite3.connect(p)\n"
            "c.execute('PRAGMA journal_mode=WAL')\n"
            "c.execute('PRAGMA wal_autocheckpoint=0')\n"
            "c.execute(\"INSERT INTO app_meta(key,value_json) VALUES('crash_commit','123') ON CONFLICT(key) DO UPDATE SET value_json='123'\")\n"
            "c.commit()\n"
            "os._exit(0)\n"
        )
        subprocess.run([sys.executable, "-c", code], check=True)
        wal = Path(str(self.db_path) + "-wal")
        self.assertTrue(wal.exists())
        self.db = BorionDatabase(self.db_path)
        self.assertEqual(self.db._meta_get("crash_commit"), 123)
        self.assertEqual(self.db.integrity_check(), "ok")

    def test_corrupt_crash_wal_header_is_blocked_instead_of_silently_ignored(self):
        self.db.import_legacy_backup(sample_backup())
        self.db.close()
        code = (
            "import sqlite3, os\n"
            f"p={str(self.db_path)!r}\n"
            "c=sqlite3.connect(p)\n"
            "c.execute('PRAGMA journal_mode=WAL')\n"
            "c.execute('PRAGMA wal_autocheckpoint=0')\n"
            "c.execute(\"INSERT INTO app_meta(key,value_json) VALUES('latest_commit','456') ON CONFLICT(key) DO UPDATE SET value_json='456'\")\n"
            "c.commit()\n"
            "os._exit(0)\n"
        )
        subprocess.run([sys.executable, "-c", code], check=True)
        wal = Path(str(self.db_path) + "-wal")
        data = bytearray(wal.read_bytes())
        self.assertGreaterEqual(len(data), 32)
        data[0] ^= 0xFF
        wal.write_bytes(data)
        before = wal.read_bytes()
        with self.assertRaises(IntegrityError):
            BorionDatabase(self.db_path)
        self.assertEqual(wal.read_bytes(), before)
        self.db = BorionDatabase(self.root / "replacement.sqlite")

    def test_backup_preflight_low_disk_blocks_before_destination_is_created(self):
        self.db.import_legacy_backup(sample_backup())
        destination = self.root / "blocked-low-disk.borion"
        with patch("core.borion_core.shutil.disk_usage", return_value=SimpleNamespace(total=100, used=99, free=1)):
            with self.assertRaises(IntegrityError):
                self.db.create_borion_backup(destination)
        self.assertFalse(destination.exists())
        self.assertEqual(self.db.integrity_check(), "ok")

    def test_restore_preflight_low_disk_preserves_existing_target_before_any_replace(self):
        self.db.import_legacy_backup(sample_backup())
        incoming = self.root / "incoming.borion"
        self.db.create_borion_backup(incoming)
        target = self.root / "restore-target.sqlite"
        self.db.create_sqlite_snapshot(target)
        before = target.read_bytes()
        pre_dir = self.root / "pre-restore-low-disk"
        with patch("core.borion_core.shutil.disk_usage", return_value=SimpleNamespace(total=100, used=99, free=1)):
            with self.assertRaises(IntegrityError):
                restore_borion_archive(incoming, target, pre_dir)
        self.assertEqual(target.read_bytes(), before)
        self.assertFalse(pre_dir.exists())

    def test_startup_blocks_sqlite_foreign_key_violation(self):
        self.db.import_legacy_backup(sample_backup())
        self.db.close()
        raw = sqlite3.connect(self.db_path)
        try:
            raw.execute("PRAGMA foreign_keys=OFF")
            raw.execute("INSERT INTO transactions(profile_id,id,raw_json) VALUES('ghost-profile','ghost-tx','{}')")
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(IntegrityError):
            BorionDatabase(self.db_path)
        self.db = BorionDatabase(self.root / "replacement-after-fk.sqlite")

    def test_startup_blocks_canonical_payload_checksum_mismatch(self):
        self.db.import_legacy_backup(sample_backup())
        self.db.close()
        raw = sqlite3.connect(self.db_path)
        try:
            payload = json.loads(raw.execute("SELECT raw_json FROM profile_payloads WHERE profile_id='p1'").fetchone()[0])
            payload["transacoes"][0]["nome"] = "TAMPERED WITHOUT HASH"
            raw.execute("UPDATE profile_payloads SET raw_json=? WHERE profile_id='p1'", (canonical_json(payload),))
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(IntegrityError):
            BorionDatabase(self.db_path)
        self.db = BorionDatabase(self.root / "replacement-after-tamper.sqlite")

    def test_startup_repairs_derived_index_drift_without_touching_payload_or_revision(self):
        self.db.import_legacy_backup(sample_backup())
        before_payload = canonical_json(self.db.load_profile_data("p1"))
        before_revision = self.db.get_profile_revision("p1")
        expected_count = self.db.conn.execute("SELECT COUNT(*) FROM normalized_entities WHERE profile_id='p1'").fetchone()[0]
        self.db.close()
        raw = sqlite3.connect(self.db_path)
        try:
            victim = raw.execute("SELECT rowid FROM normalized_entities WHERE profile_id='p1' LIMIT 1").fetchone()[0]
            raw.execute("DELETE FROM normalized_entities WHERE rowid=?", (victim,))
            raw.commit()
        finally:
            raw.close()
        self.db = BorionDatabase(self.db_path)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before_payload)
        self.assertEqual(self.db.get_profile_revision("p1"), before_revision)
        repaired_count = self.db.conn.execute("SELECT COUNT(*) FROM normalized_entities WHERE profile_id='p1'").fetchone()[0]
        self.assertEqual(repaired_count, expected_count)
        repair_meta = json.loads(self.db.conn.execute("SELECT value_json FROM app_meta WHERE key='lastIndexRepair'").fetchone()[0])
        self.assertIn("p1", repair_meta.get("profiles", []))
        self.assertEqual(repair_meta.get("reason"), "startup_derived_index_drift")

    def test_real_process_kill_after_compound_payload_does_not_commit_partial_state(self):
        self.db.import_legacy_backup(sample_backup())
        before_payload = canonical_json(self.db.load_profile_data("p1"))
        before_revision = self.db.get_profile_revision("p1")
        self.db.close()
        child_lines = [
            "import os",
            "from core.borion_core import BorionDatabase",
            f"db=BorionDatabase({str(self.db_path)!r})",
            "rev=db.get_profile_revision('p1')",
            "ops=[{'action':'update','path':'transacoes','entityId':'tx1a','patch':{'nome':'CRASH-MUST-ROLLBACK'}}]",
            "def kill(point):",
            "    if point == 'after_payload': os._exit(91)",
            "db.apply_compound_operations('p1', ops, kind='crash_test', expected_revision=rev, failure_injector=kill)",
            "os._exit(92)",
        ]
        proc = subprocess.run([sys.executable, "-c", "\n".join(child_lines)], cwd=str(Path(__file__).resolve().parents[1]))
        self.assertEqual(proc.returncode, 91)
        self.db = BorionDatabase(self.db_path)
        self.assertEqual(self.db.get_profile_revision("p1"), before_revision)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before_payload)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM compound_operations WHERE kind='crash_test'").fetchone()[0], 0)
        self.assertEqual(self.db.integrity_check(), "ok")

    def test_schema_v3_upgrades_to_v6_without_rewriting_payload(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.load_profile_data("p1"))
        self.db.close()
        raw = sqlite3.connect(self.db_path)
        try:
            # Simulate the v3 checkpoint shape: revision column absent and latest migration 3.
            raw.execute("ALTER TABLE profile_payloads RENAME TO profile_payloads_v4")
            raw.execute("CREATE TABLE profile_payloads (profile_id TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE, raw_json TEXT NOT NULL, sha256 TEXT NOT NULL, updated_at INTEGER NOT NULL)")
            raw.execute("INSERT INTO profile_payloads(profile_id,raw_json,sha256,updated_at) SELECT profile_id,raw_json,sha256,updated_at FROM profile_payloads_v4")
            raw.execute("DROP TABLE profile_payloads_v4")
            raw.execute("DELETE FROM schema_migrations WHERE version>3")
            raw.execute("INSERT OR IGNORE INTO schema_migrations(version,applied_at) VALUES(3,0)")
            raw.commit()
        finally:
            raw.close()
        self.db = BorionDatabase(self.db_path)
        cols = {r[1] for r in self.db.conn.execute("PRAGMA table_info(profile_payloads)")}
        self.assertIn("revision", cols)
        self.assertEqual(self.db.get_profile_revision("p1"), 0)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before)
        self.assertEqual(self.db.conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], SCHEMA_VERSION)

    def test_optimistic_revision_blocks_stale_whole_profile_save(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        first = self.db.load_profile_data("p1")
        first["transacoes"][0]["nome"] = "Primeira edição"
        result = self.db.save_profile_data("p1", first, expected_revision=rev)
        self.assertGreater(result["revision"], rev)
        stale = copy.deepcopy(first)
        stale["transacoes"][0]["nome"] = "Edição velha"
        with self.assertRaises(ConflictError):
            self.db.save_profile_data("p1", stale, expected_revision=rev)
        self.assertEqual(self.db.load_profile_data("p1")["transacoes"][0]["nome"], "Primeira edição")

    def test_ipc_purpose_specific_crud_increments_revision_and_rejects_stale_command(self):
        self.db.import_legacy_backup(sample_backup())
        snap = dispatch_desktop_command(self.db, "desktop_load_account")
        rev = snap["__desktopMeta"]["profileRevisions"]["p1"]
        created = dispatch_desktop_command(self.db, "desktop_account_create", {
            "profileId":"p1", "expectedRevision":rev, "item":{"id":"ipc-acc","nome":"IPC","saldo":12.34}
        })
        self.assertTrue(created["ok"])
        self.assertGreater(created["revision"], rev)
        with self.assertRaises(ConflictError):
            dispatch_desktop_command(self.db, "desktop_account_update", {
                "profileId":"p1", "expectedRevision":rev, "entityId":"ipc-acc", "patch":{"saldo":99}
            })
        row = self.db.conn.execute("SELECT balance_cents FROM accounts WHERE profile_id='p1' AND id='ipc-acc'").fetchone()
        self.assertEqual(row[0], 1234)

    def test_ipc_all_critical_entity_commands_roundtrip(self):
        self.db.import_legacy_backup(sample_backup())
        cases = {
            "transaction":{"id":"ipc-tx","tipo":"variavel","valor":1},
            "account":{"id":"ipc-account","nome":"Conta","saldo":2},
            "card":{"id":"ipc-card","nome":"Card","limite":3},
            "fixed_expense":{"id":"ipc-fixed","nome":"Fixa","valor":4},
            "boleto":{"id":"ipc-bill","valor":5},
            "transfer":{"id":"ipc-transfer","valor":6},
            "goal":{"id":"ipc-goal","valor":7},
            "subscription":{"id":"ipc-sub","valor":8},
            "reserve_box":{"id":"ipc-box","saldo":9},
            "reserve_move":{"id":"ipc-move","boxId":"box1","valor":10},
            "check":{"id":"ipc-check","valor":11},
        }
        for name, item in cases.items():
            rev = self.db.get_profile_revision("p1")
            created = dispatch_desktop_command(self.db, f"desktop_{name}_create", {"profileId":"p1","expectedRevision":rev,"item":item})
            self.assertTrue(created["ok"]); self.assertGreater(created["revision"], rev)
            rev = created["revision"]
            updated = dispatch_desktop_command(self.db, f"desktop_{name}_update", {"profileId":"p1","expectedRevision":rev,"entityId":item["id"],"patch":{"desktopIpcEdited":True}})
            self.assertTrue(updated["entity"]["desktopIpcEdited"]); rev = updated["revision"]
            deleted = dispatch_desktop_command(self.db, f"desktop_{name}_delete", {"profileId":"p1","expectedRevision":rev,"entityId":item["id"]})
            self.assertTrue(deleted["deleted"])
        self.assertEqual(self.db.integrity_check(), "ok")


    def test_reference_audit_clean_sample_has_no_issues(self):
        self.db.import_legacy_backup(sample_backup())
        report = self.db.audit_references("p1")
        self.assertTrue(report["valid"])
        self.assertEqual(report["counts"]["error"], 0)
        self.assertEqual(report["counts"]["warning"], 0)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM reference_issues WHERE profile_id='p1'").fetchone()[0], 0)

    def test_reference_audit_ports_exact_7126_data_guard_rules_without_deleting_data(self):
        payload = sample_backup()
        d = payload["dataByProfile"]["p1"]
        d["fixaPagamentos"][0]["fixaId"] = "missing-fixed"
        d["assinaturaCobrancas"][0]["assinaturaId"] = "missing-sub"
        d["transferencias"][0].update({"origemTipo":"conta","origemId":"missing-account","destinoTipo":"conta","destinoId":"acc1"})
        report = self.db.import_legacy_backup(payload)
        self.assertEqual(report.profiles, 2)
        audit = self.db.audit_references("p1")
        kinds = {i["kind"] for i in audit["issues"] if i["legacyRule"]}
        self.assertEqual(kinds, {"pagamento_sem_despesa","cobranca_sem_assinatura","transferencia_sem_origem"})
        self.assertEqual(audit["counts"]["error"], 3)
        # Import is diagnostic-only: historic records are preserved byte-for-byte.
        loaded = self.db.load_profile_data("p1")
        self.assertEqual(loaded["fixaPagamentos"][0]["fixaId"], "missing-fixed")
        self.assertEqual(loaded["assinaturaCobrancas"][0]["assinaturaId"], "missing-sub")

    def test_reference_audit_expanded_relations_are_warnings_and_indexed(self):
        payload = sample_backup()
        d = payload["dataByProfile"]["p1"]
        d["refunds"][0]["transactionId"] = "missing-tx"
        d["reservas"]["moves"][0]["boxId"] = "missing-box"
        d["moedasEstrangeiras"]["moves"][0]["positionId"] = "missing-position"
        d["notificacoes"][0]["lembreteId"] = "missing-agenda"
        d["transacoes"][0]["tagIds"] = ["missing-tag"]
        self.db.import_legacy_backup(payload)
        audit = self.db.audit_references("p1")
        kinds = {i["kind"] for i in audit["issues"]}
        for expected in ("refund_sem_transacao","movimento_sem_reserva","movimento_cambio_sem_posicao","notificacao_sem_lembrete","transacao_sem_tag"):
            self.assertIn(expected, kinds)
        self.assertEqual(audit["counts"]["error"], 0)
        self.assertGreaterEqual(audit["counts"]["warning"], 5)
        indexed = self.db.conn.execute("SELECT COUNT(*) FROM reference_issues WHERE profile_id='p1' AND severity='warning'").fetchone()[0]
        self.assertEqual(indexed, audit["counts"]["warning"] + audit["counts"].get("error",0))

    def test_ipc_reference_audit_is_narrow_read_only_command(self):
        self.db.import_legacy_backup(sample_backup())
        result = dispatch_desktop_command(self.db, "desktop_audit_references", {"profileId":"p1"})
        self.assertEqual(result["profileId"], "p1")
        self.assertTrue(result["valid"])
        all_profiles = dispatch_desktop_command(self.db, "desktop_audit_references", {})
        self.assertIn("p1", all_profiles["profiles"])
        self.assertIn("p2", all_profiles["profiles"])


    def test_targeted_crud_rejects_new_broken_reference_but_preserves_legacy_issues(self):
        payload = sample_backup()
        payload["dataByProfile"]["p1"]["refunds"][0]["transactionId"] = "legacy-missing-tx"
        self.db.import_legacy_backup(payload)
        # Existing historical warning does not prevent unrelated valid CRUD.
        created = self.db.create_account("p1", {"id":"safe-account","nome":"Segura","saldo":1})
        self.assertEqual(created["id"], "safe-account")
        # But a new targeted operation may not introduce another broken reference.
        with self.assertRaises(ValidationError):
            self.db.create_entity("p1", ("reservas","moves"), {"id":"bad-move","boxId":"missing-box","valor":10})
        self.assertFalse(any(x.get("id") == "bad-move" for x in self.db.load_profile_data("p1")["reservas"]["moves"]))

    def test_targeted_crud_blocks_deleting_entity_that_would_create_orphan(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.load_profile_data("p1"))
        with self.assertRaises(ValidationError):
            self.db.delete_entity("p1", ("reservas","boxes"), "box1")
        with self.assertRaises(ValidationError):
            self.db.delete_entity("p1", ("fixas",), "fixed1")
        with self.assertRaises(ValidationError):
            self.db.delete_entity("p1", ("assinaturas",), "sub1")
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM entity_tombstones").fetchone()[0], 0)

    def test_targeted_update_rejects_new_broken_reference_atomically(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        with self.assertRaises(ValidationError):
            self.db.update_entity("p1", ("reservas","moves"), "move1", {"boxId":"missing-box"}, expected_revision=rev)
        self.assertEqual(self.db.load_profile_data("p1")["reservas"]["moves"][0]["boxId"], "box1")
        self.assertEqual(self.db.get_profile_revision("p1"), rev)


    def test_whole_profile_data_guard_blocks_sudden_zero_without_new_tombstones(self):
        self.db.import_legacy_backup(sample_backup())
        before = self.db.load_profile_data("p1")
        rev = self.db.get_profile_revision("p1")
        candidate = copy.deepcopy(before)
        candidate["transacoes"] = []
        with self.assertRaises(IntegrityError):
            self.db.save_profile_data("p1", candidate, expected_revision=rev)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), canonical_json(before))
        self.assertEqual(self.db.get_profile_revision("p1"), rev)

    def test_whole_profile_data_guard_allows_drop_only_with_new_exact_tombstones(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        candidate = self.db.load_profile_data("p1")
        removed_ids = [str(x["id"]) for x in candidate["transacoes"]]
        candidate["transacoes"] = []
        candidate.setdefault("__syncMeta", {}).setdefault("tombstones", {})["transacoes"] = {rid:{"id":rid,"deletedAt":1} for rid in removed_ids}
        result = self.db.save_profile_data("p1", candidate, expected_revision=rev)
        self.assertEqual(self.db.load_profile_data("p1")["transacoes"], [])
        self.assertTrue(result["dataGuard"]["tombstoneCovered"])

    def test_whole_profile_data_guard_rejects_reused_old_tombstone(self):
        payload = sample_backup()
        d = payload["dataByProfile"]["p1"]
        d.setdefault("__syncMeta", {}).setdefault("tombstones", {})["bens"] = {"asset1":{"id":"asset1","deletedAt":1}}
        self.db.import_legacy_backup(payload)
        rev = self.db.get_profile_revision("p1")
        candidate = self.db.load_profile_data("p1")
        candidate["bens"] = []
        with self.assertRaises(IntegrityError):
            self.db.save_profile_data("p1", candidate, expected_revision=rev)
        self.assertEqual(len(self.db.load_profile_data("p1")["bens"]), 1)

    def test_whole_profile_data_guard_allows_non_destructive_multi_collection_save(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        candidate = self.db.load_profile_data("p1")
        candidate["transacoes"][0]["nome"] = "Editada"
        candidate["metas"][0]["valor"] = 281000
        result = self.db.save_profile_data("p1", candidate, expected_revision=rev)
        self.assertEqual(result["dataGuard"]["suspiciousDropReasons"], [])
        self.assertEqual(self.db.load_profile_data("p1")["metas"][0]["valor"], 281000)

    def test_compound_card_purchase_save_accepts_complete_links_and_blocks_partial_delete(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        candidate = self.db.load_profile_data("p1")
        parcel = candidate["cartoes"][0]["parcelas"][0]
        parcel.update({
            "valorParcela": 125.50, "parcelaTotal": 2, "dataCompra": "2026-08",
            "apareceDespesas": True, "despesaTipo": "variavel",
            "despesaTransacaoId": "cardflow-tx", "despesaTransacaoIds": ["cardflow-tx"]
        })
        candidate["transacoes"].append({
            "id":"cardflow-tx", "tipo":"variavel", "nome":"Compra cartão",
            "data":"2026-08-15", "categoria":"Outro", "valor":125.50,
            "formaPagamento":"Crédito", "viaCartaoId":"card1", "viaParcelaId":"parc1"
        })
        result = self.db.save_profile_data("p1", candidate, expected_revision=rev)
        self.assertEqual(result["compoundGuard"]["newReferenceIssues"], 0)
        self.assertEqual(result["referenceIntegrity"]["counts"]["warning"], 0)
        with self.assertRaises(ValidationError):
            self.db.delete_entity("p1", ("transacoes",), "cardflow-tx", expected_revision=result["revision"])
        self.assertTrue(any(t.get("id") == "cardflow-tx" for t in self.db.load_profile_data("p1")["transacoes"]))

    def test_compound_whole_profile_save_blocks_new_broken_card_relation_atomically(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        before = canonical_json(self.db.load_profile_data("p1"))
        candidate = self.db.load_profile_data("p1")
        candidate["transacoes"].append({
            "id":"orphan-card-tx", "tipo":"variavel", "data":"2026-08-20", "valor":10,
            "formaPagamento":"Crédito", "viaCartaoId":"card1", "viaParcelaId":"missing-parcel"
        })
        with self.assertRaises(IntegrityError):
            self.db.save_profile_data("p1", candidate, expected_revision=rev)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before)
        self.assertEqual(self.db.get_profile_revision("p1"), rev)

    def test_compound_reserve_goal_agenda_relations_are_bidirectional_and_protected(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        candidate = self.db.load_profile_data("p1")
        box = candidate["reservas"]["boxes"][0]
        goal = candidate["metas"][0]
        agenda = candidate["agenda"][0]
        box.update({"metaId":"goal1", "agendaReminderId":"agenda1", "accountId":"acc1"})
        goal["reservaId"] = "box1"
        agenda.update({"origem":"reserva", "reservaId":"box1"})
        result = self.db.save_profile_data("p1", candidate, expected_revision=rev)
        self.assertEqual(result["referenceIntegrity"]["counts"]["warning"], 0)
        with self.assertRaises(ValidationError):
            self.db.delete_entity("p1", ("metas",), "goal1", expected_revision=result["revision"])
        with self.assertRaises(ValidationError):
            self.db.delete_entity("p1", ("agenda",), "agenda1", expected_revision=result["revision"])
        loaded = self.db.load_profile_data("p1")
        self.assertEqual(loaded["reservas"]["boxes"][0]["metaId"], "goal1")
        self.assertEqual(loaded["agenda"][0]["reservaId"], "box1")

    def test_paid_invoice_reserve_move_link_is_protected_and_compound_failure_rolls_back(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        candidate = self.db.load_profile_data("p1")
        candidate["cartoes"][0].setdefault("faturasPagas", []).append({
            "id":"invoicepay1", "competencia":"2026-08", "valor":125.50,
            "origemTipo":"reserva", "reservaId":"box1", "reservaMoveId":"move1",
            "accountId":None, "data":"2026-08-27"
        })
        result = self.db.save_profile_data("p1", candidate, expected_revision=rev)
        with self.assertRaises(ValidationError):
            self.db.delete_entity("p1", ("reservas","moves"), "move1", expected_revision=result["revision"])

        before = canonical_json(self.db.load_profile_data("p1"))
        next_rev = self.db.get_profile_revision("p1")
        broken_by_crash = self.db.load_profile_data("p1")
        broken_by_crash["cartoes"][0]["parcelas"][0].update({
            "despesaTransacaoId":"compound-crash-tx", "despesaTransacaoIds":["compound-crash-tx"]
        })
        broken_by_crash["transacoes"].append({
            "id":"compound-crash-tx", "tipo":"variavel", "data":"2026-08-28", "valor":22,
            "viaCartaoId":"card1", "viaParcelaId":"parc1"
        })
        def inject(point):
            if point == "after_payload":
                raise RuntimeError("simulated compound crash")
        with self.assertRaises(RuntimeError):
            self.db.save_profile_data("p1", broken_by_crash, expected_revision=next_rev, failure_injector=inject)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before)
        self.assertEqual(self.db.get_profile_revision("p1"), next_rev)


    def test_current_json_without_backup_type_is_detected_previewed_and_imported_losslessly(self):
        current = sample_backup()
        current.pop("type", None)
        current.pop("backupSchema", None)
        current["__syncMeta640"] = {"schemaVersion":6401, "profileTombstones":{}}
        info = detect_legacy_json_format(current)
        self.assertEqual(info["format"], "borion-current-json")
        self.assertEqual(info["version"], 6401)
        preview = build_legacy_import_preview(current)
        self.assertEqual(preview["profileCount"], 2)
        self.assertGreater(preview["recordCount"], 0)
        result = self.db.import_legacy_json(current)
        self.assertTrue(result["roundtrip"]["ok"])
        self.assertEqual(self.db._meta_get("source_json_format"), "borion-current-json")

    def test_single_profile_v2_backup_is_normalized_and_imported_without_losing_profile_data(self):
        data = sample_profile_data(7)
        payload = {
            "type":"multicap-profile-backup", "version":2,
            "exportedAt":"2026-08-27T10:00:00Z",
            "profile":{"id":"solo","name":"Solo","email":"solo@example.test","customMeta":{"x":1}},
            "data":copy.deepcopy(data),
        }
        normalized, info = normalize_legacy_json(payload)
        self.assertEqual(info["format"], "multicap-profile-backup")
        self.assertEqual(normalized["profiles"][0]["customMeta"], {"x":1})
        result = self.db.import_legacy_json(payload)
        self.assertTrue(result["roundtrip"]["ok"])
        loaded = self.db.load_profile_data("solo")
        self.assertEqual(canonical_json(loaded), canonical_json(data))
        self.assertEqual(self.db._meta_get("source_json_version"), 2)

    def test_legacy_zip_can_contain_raw_current_json_and_is_recognized_by_content(self):
        current = sample_backup()
        current.pop("type", None)
        current["__syncMeta640"] = {"schemaVersion":6401}
        archive = self.root / "legacy-current.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("random-folder/whatever.json", json.dumps(current, ensure_ascii=False))
            z.writestr("readme.txt", "old Borion archive")
        loaded = load_legacy_backup_archive(archive)
        self.assertEqual(detect_legacy_json_format(loaded)["format"], "borion-current-json")
        report = import_legacy_backup_archive(archive, self.db)
        self.assertEqual(report.profiles, 2)

    def test_unsupported_single_profile_version_fails_closed(self):
        payload = {"type":"multicap-profile-backup", "version":1, "profile":{"id":"p"}, "data":{}}
        with self.assertRaises(ValidationError):
            detect_legacy_json_format(payload)
        with self.assertRaises(ValidationError):
            self.db.import_legacy_json(payload)

    def test_import_preview_reports_duplicate_entity_ids_without_repairing_source(self):
        payload = sample_backup()
        duplicate = copy.deepcopy(payload["dataByProfile"]["p1"]["transacoes"][0])
        payload["dataByProfile"]["p1"]["transacoes"].append(duplicate)
        before = canonical_json(payload)
        preview = build_legacy_import_preview(payload)
        self.assertGreaterEqual(preview["duplicateIdCount"], 1)
        p1 = next(p for p in preview["profiles"] if p["id"] == "p1")
        self.assertIn("tx1a", p1["duplicateIds"]["transacoes"])
        self.assertEqual(canonical_json(payload), before)

    def test_roundtrip_comparator_detects_one_cent_financial_change(self):
        source = sample_backup()
        modified = copy.deepcopy(source)
        modified["dataByProfile"]["p1"]["transacoes"][0]["valor"] += 0.01
        comparison = compare_legacy_roundtrip(source, modified)
        self.assertFalse(comparison["ok"])
        self.assertTrue(any(e.get("collection") == "transacoes" and e.get("field") == "moneySha256" for e in comparison["errors"]))


    def test_future_legacy_schemas_are_blocked_fail_closed(self):
        future_backup = sample_backup()
        future_backup["backupSchema"] = 9999
        with self.assertRaises(ValidationError):
            detect_legacy_json_format(future_backup)
        future_current = sample_backup()
        future_current.pop("type", None)
        future_current["__syncMeta640"] = {"schemaVersion":9999}
        with self.assertRaises(ValidationError):
            detect_legacy_json_format(future_current)

    def test_safe_import_creates_verified_preimport_backup_before_replacement(self):
        self.db.import_legacy_backup(sample_backup())
        before = self.db.export_legacy_snapshot()
        replacement = sample_backup()
        replacement["dataByProfile"]["p1"]["transacoes"][0]["valor"] = 7777.77
        result = self.db.safe_import_legacy_json(replacement, self.root / "backups")
        pre = Path(result["preImportBackup"])
        self.assertTrue(pre.exists())
        validate_borion_archive(pre)
        restored_dir = self.root / "verify-preimport"
        restored_dir.mkdir()
        restored_db = restored_dir / "pre.sqlite"
        restore_borion_archive(pre, restored_db, self.root / "pre-restore-safety")
        old = BorionDatabase(restored_db)
        try:
            old_snapshot = old.export_legacy_snapshot()
            self.assertEqual(canonical_json(old_snapshot["dataByProfile"]), canonical_json(before["dataByProfile"]))
        finally:
            old.close()
        self.assertEqual(self.db.load_profile_data("p1")["transacoes"][0]["valor"], 7777.77)

    def test_safe_import_failure_preserves_current_database_and_keeps_preimport_backup(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.export_legacy_snapshot()["dataByProfile"])
        replacement = sample_backup()
        replacement["dataByProfile"]["p1"]["transacoes"][0]["valor"] = 9999
        def inject(point):
            if point == "after_profile:p1":
                raise RuntimeError("simulated import crash")
        with self.assertRaises(RuntimeError):
            self.db.safe_import_legacy_json(replacement, self.root / "backups", failure_injector=inject)
        after = canonical_json(self.db.export_legacy_snapshot()["dataByProfile"])
        self.assertEqual(after, before)
        backups = list((self.root / "backups").glob("pre-import-*.borion"))
        self.assertEqual(len(backups), 1)
        validate_borion_archive(backups[0])

    def test_reference_audit_covers_fixed_boleto_transfer_subscription_and_refund_financial_links(self):
        data = sample_profile_data(1)
        data["fixaPagamentos"].append({"id":"fp-bad","fixaId":"fixed1","origemPagamento":"reserva","reservaId":"missing-box","reservaMoveId":"missing-move"})
        data["boletos"][0]["pagamentos"] = [{"id":"bp-bad","accountId":"missing-account","valor":80}]
        data["transferencias"].append({"id":"tr-bad","origemTipo":"reserva","origemId":"missing-reserve","destinoTipo":"conta","destinoId":"missing-account"})
        data["assinaturaCobrancas"].append({"id":"charge-bad","assinaturaId":"sub1","accountId":"missing-account","cartaoId":"missing-card","reservaId":"missing-box"})
        data["refunds"].append({"id":"refund-bad","transactionId":"tx1a","cardId":"missing-card","purchaseId":"missing-parcel","reserveBoxId":"missing-box"})
        kinds = {x["kind"] for x in build_reference_integrity_report(data)["issues"]}
        expected = {
            "pagamento_fixa_sem_reserva","pagamento_fixa_sem_movimento_reserva","pagamento_boleto_sem_conta",
            "transferencia_sem_reserva_origem","transferencia_sem_destino","cobranca_sem_conta","cobranca_sem_cartao",
            "cobranca_sem_reserva","refund_sem_cartao","refund_sem_compra","refund_sem_reserva",
        }
        self.assertTrue(expected.issubset(kinds), expected - kinds)

    def test_compound_subscription_card_charge_and_transaction_commit_atomically(self):
        self.db.import_legacy_backup(sample_backup())
        before = self.db.load_profile_data("p1")
        card = copy.deepcopy(before["cartoes"][0])
        card["parcelas"].append({
            "id":"parcel-compound","descricao":"Streaming","valor":39.90,
            "viaAssinaturaId":"sub1","assinaturaCobrancaId":"charge-compound","despesaTransacaoId":"tx-compound",
        })
        ops = [
            {"action":"update","path":"cartoes","entityId":"card1","patch":card},
            {"action":"create","path":"assinaturaCobrancas","item":{"id":"charge-compound","assinaturaId":"sub1","cartaoId":"card1","parcelaId":"parcel-compound","transacaoId":"tx-compound","status":"cobrada","valor":39.90}},
            {"action":"create","path":"transacoes","item":{"id":"tx-compound","tipo":"variavel","nome":"Streaming","data":"2026-08-27","valor":39.90,"accountId":"acc1","viaCartaoId":"card1","viaParcelaId":"parcel-compound","viaAssinaturaId":"sub1","assinaturaCobrancaId":"charge-compound"}},
        ]
        rev = self.db.get_profile_revision("p1")
        result = self.db.apply_compound_operations("p1", ops, kind="subscription_credit_charge", expected_revision=rev)
        self.assertEqual(result["revision"], rev + 1)
        self.assertEqual(result["operationCount"], 3)
        self.assertEqual(result["referenceIntegrity"]["issues"], [])
        after = self.db.load_profile_data("p1")
        self.assertTrue(any(x["id"] == "charge-compound" for x in after["assinaturaCobrancas"]))
        self.assertTrue(any(x["id"] == "tx-compound" for x in after["transacoes"]))
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM compound_operations WHERE operation_id=?", (result["operationId"],)).fetchone()[0], 1)

    def test_compound_partial_financial_link_is_blocked_without_revision_or_audit_log(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        before = canonical_json(self.db.load_profile_data("p1"))
        with self.assertRaises(ValidationError):
            self.db.apply_compound_operations("p1", [
                {"action":"create","path":"assinaturaCobrancas","item":{"id":"bad-charge","assinaturaId":"sub1","parcelaId":"missing-parcel","transacaoId":"missing-tx"}}
            ], expected_revision=rev)
        self.assertEqual(self.db.get_profile_revision("p1"), rev)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM compound_operations").fetchone()[0], 0)

    def test_compound_failure_after_reindex_rolls_back_payload_tombstones_and_operation_log(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        before = canonical_json(self.db.load_profile_data("p1"))
        def inject(point):
            if point == "after_reindex":
                raise RuntimeError("simulated compound crash")
        with self.assertRaises(RuntimeError):
            self.db.apply_compound_operations("p1", [
                {"action":"delete","path":"estornos","entityId":"est1"},
                {"action":"create","path":"estornos","item":{"id":"est-new","valor":9.99}},
            ], kind="estorno_replace", expected_revision=rev, failure_injector=inject)
        self.assertEqual(self.db.get_profile_revision("p1"), rev)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM entity_tombstones WHERE entity_id='est1'").fetchone()[0], 0)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM compound_operations").fetchone()[0], 0)

    def test_compound_large_explicit_delete_passes_data_guard_and_records_exact_local_tombstones(self):
        self.db.import_legacy_backup(sample_backup())
        data = self.db.load_profile_data("p1")
        for i in range(10):
            data["transacoes"].append({"id":f"bulk{i}","tipo":"variavel","nome":"bulk","data":"2026-08-20","valor":1,"accountId":"acc1"})
        self.db.save_profile_data("p1", data)
        rev = self.db.get_profile_revision("p1")
        result = self.db.apply_compound_operations("p1", [
            {"action":"delete","path":"transacoes","entityId":f"bulk{i}"} for i in range(10)
        ], kind="explicit_bulk_delete", expected_revision=rev)
        self.assertEqual(result["revision"], rev + 1)
        self.assertEqual(len(self.db.load_profile_data("p1")["transacoes"]), 2)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM entity_tombstones WHERE profile_id='p1' AND collection_path='transacoes' AND entity_id LIKE 'bulk%'").fetchone()[0], 10)

    def test_compound_stale_revision_duplicate_id_and_unsupported_path_fail_closed(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        self.db.create_transaction("p1", {"id":"fresh","tipo":"variavel","data":"2026-08-27","valor":1,"accountId":"acc1"})
        with self.assertRaises(ConflictError):
            self.db.apply_compound_operations("p1", [{"action":"create","path":"estornos","item":{"id":"x"}}], expected_revision=rev)
        current = self.db.get_profile_revision("p1")
        with self.assertRaises(ValidationError):
            self.db.apply_compound_operations("p1", [{"action":"create","path":"transacoes","item":{"id":"fresh","valor":2}}], expected_revision=current)
        with self.assertRaises(ValidationError):
            self.db.apply_compound_operations("p1", [{"action":"create","path":"secrets","item":{"id":"hack"}}], expected_revision=current)
        self.assertEqual(self.db.get_profile_revision("p1"), current)

    def test_compound_delete_referenced_account_is_blocked_even_though_delete_is_explicit(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        with self.assertRaises(ValidationError):
            self.db.apply_compound_operations("p1", [{"action":"delete","path":"contas","entityId":"acc1"}], expected_revision=rev)
        self.assertTrue(any(x["id"] == "acc1" for x in self.db.load_profile_data("p1")["contas"]))
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM entity_tombstones WHERE entity_id='acc1'").fetchone()[0], 0)

    def test_compound_account_delete_succeeds_only_when_all_active_references_are_retargeted_in_same_bundle(self):
        self.db.import_legacy_backup(sample_backup())
        data = self.db.load_profile_data("p1")
        # Fixture has account references in transactions; retarget every active direct reference.
        ops = []
        for tx in data["transacoes"]:
            ops.append({"action":"update","path":"transacoes","entityId":tx["id"],"patch":{**tx,"accountId":"carteira-fixa"}})
        # No other fixture records point at acc1 by default.
        ops.append({"action":"delete","path":"contas","entityId":"acc1"})
        result = self.db.apply_compound_operations("p1", ops, kind="account_delete_retarget", expected_revision=self.db.get_profile_revision("p1"))
        self.assertTrue(result["ok"])
        after = self.db.load_profile_data("p1")
        self.assertFalse(any(x["id"] == "acc1" for x in after["contas"]))
        self.assertTrue(all(x.get("accountId") == "carteira-fixa" for x in after["transacoes"]))

    def test_ipc_compound_contract_and_audit_listing_are_narrow_and_revisioned(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        result = dispatch_desktop_command(self.db, "desktop_apply_compound", {
            "profileId":"p1","expectedRevision":rev,"kind":"ipc_test",
            "operations":[
                {"action":"create","path":"estornos","item":{"id":"ipc-est","valor":1.25}},
                {"action":"create","path":"bens","item":{"id":"ipc-asset","nome":"Teste","valor":10}},
            ],
        })
        self.assertEqual(result["revision"], rev + 1)
        listing = dispatch_desktop_command(self.db, "desktop_list_compound_operations", {"profileId":"p1","limit":10})
        self.assertEqual(listing["operations"][0]["kind"], "ipc_test")
        self.assertEqual(listing["operations"][0]["operationCount"], 2)

    def test_existing_database_restore_requires_verified_pre_restore_borion(self):
        self.db.import_legacy_backup(sample_backup())
        archive = self.root / "restore-required.borion"
        self.db.create_borion_backup(archive)
        self.db.close()
        with self.assertRaises(ValidationError):
            restore_borion_archive(archive, self.db_path)
        self.db = BorionDatabase(self.db_path)
        self.assertEqual(self.db.integrity_check(), "ok")

    def test_pre_restore_backup_is_borion_and_failed_install_restores_old_main_and_sidecar(self):
        self.db.import_legacy_backup(sample_backup())
        archive = self.root / "restore-source-v6.borion"
        self.db.create_borion_backup(archive)
        self.db.create_transaction("p1", {"id":"survive-restore-failure","tipo":"variavel","data":"2026-08-27","valor":8,"accountId":"acc1"})
        self.db.close()
        shm = Path(str(self.db_path) + "-shm")
        shm.write_bytes(b"OLD-SIDECAR-MARKER")
        original_replace = os.replace
        def selective_replace(src, dst):
            if str(src).endswith(".restore.tmp"):
                raise OSError("simulated install failure after quarantine")
            return original_replace(src, dst)
        pre_dir = self.root / "pre-restore-borion"
        with patch("core.borion_core.os.replace", side_effect=selective_replace):
            with self.assertRaises(OSError):
                restore_borion_archive(archive, self.db_path, pre_restore_dir=pre_dir)
        # SQLite may clean an intentionally stale SHM while creating the mandatory
        # pre-restore snapshot; the authority is the verified pre-restore .borion + old main DB.
        backups = list(pre_dir.glob("pre-restore-*.borion"))
        self.assertEqual(len(backups), 1)
        validate_borion_archive(backups[0])
        self.db = BorionDatabase(self.db_path)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM transactions WHERE id='survive-restore-failure'").fetchone()[0], 1)

    def test_successful_restore_quarantines_and_removes_stale_sidecars(self):
        self.db.import_legacy_backup(sample_backup())
        archive = self.root / "clean-sidecars.borion"
        self.db.create_borion_backup(archive)
        self.db.create_transaction("p1", {"id":"should-disappear-after-restore","tipo":"variavel","data":"2026-08-27","valor":1,"accountId":"acc1"})
        self.db.close()
        shm = Path(str(self.db_path) + "-shm")
        shm.write_bytes(b"STALE-SHM")
        restore_borion_archive(archive, self.db_path, pre_restore_dir=self.root / "pre-sidecar")
        self.assertFalse(shm.exists())
        self.assertFalse(Path(str(self.db_path) + "-wal").exists())
        self.assertFalse(list(self.db_path.parent.glob(self.db_path.name + "*.restore-old-*")))
        self.db = BorionDatabase(self.db_path)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM transactions WHERE id='should-disappear-after-restore'").fetchone()[0], 0)

    def test_future_borion_schema_is_rejected_before_restore(self):
        self.db.import_legacy_backup(sample_backup())
        good = self.root / "good-schema.borion"
        future = self.root / "future-schema.borion"
        self.db.create_borion_backup(good)
        with zipfile.ZipFile(good, "r") as src, zipfile.ZipFile(future, "w", compression=zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                raw = src.read(info.filename)
                if info.filename == "manifest.json":
                    manifest = json.loads(raw)
                    manifest["schemaVersion"] = SCHEMA_VERSION + 100
                    raw = (canonical_json(manifest) + "\n").encode()
                dst.writestr(info.filename, raw)
        with self.assertRaises(ValidationError):
            validate_borion_archive(future)

    def test_managed_backup_rotation_deletes_only_old_valid_managed_type_and_preserves_manual_invalid(self):
        self.db.import_legacy_backup(sample_backup())
        root = self.root / "managed-backups"
        root.mkdir()
        daily = []
        for i in range(3):
            f = root / f"daily-{i}.borion"
            self.db.create_borion_backup(f, backup_type="daily")
            daily.append(f)
        manual = root / "manual-keep.borion"
        self.db.create_borion_backup(manual, backup_type="manual")
        invalid = root / "daily-corrupt.borion"
        invalid.write_bytes(b"not-a-backup")
        result = rotate_managed_backups(root, {"daily":1})
        self.assertEqual(sum(1 for f in daily if f.exists()), 1)
        self.assertTrue(manual.exists())
        self.assertTrue(invalid.exists())
        self.assertEqual(len(result["invalidPreserved"]), 1)
        self.assertEqual(len(result["deleted"]), 2)

    def test_managed_backup_creation_validates_before_rotation(self):
        self.db.import_legacy_backup(sample_backup())
        root = self.root / "managed-create"
        a = self.db.create_managed_backup(root, "daily", {"daily":2})
        b = self.db.create_managed_backup(root, "daily", {"daily":2})
        c = self.db.create_managed_backup(root, "daily", {"daily":2})
        self.assertEqual(len(list(root.glob("*.borion"))), 2)
        self.assertTrue(Path(c["path"]).exists())
        self.assertEqual(validate_borion_archive(Path(c["path"]))["backupType"], "daily")

    def test_content_dispatcher_accepts_raw_json_without_trusting_extension(self):
        file = self.root / "legacy.backupdata"
        file.write_text(canonical_json(sample_backup()), encoding="utf-8")
        loaded = load_legacy_backup_file(file)
        self.assertEqual(loaded["type"], "borion-account-backup")
        preview = preview_legacy_backup_file(file)
        self.assertEqual(preview["profileCount"], 2)
        report = import_legacy_backup_file(file, self.db)
        self.assertEqual(report.profiles, 2)

    def test_content_dispatcher_prefers_zip_signature_even_with_rar_extension(self):
        file = self.root / "legacy.rar"
        with zipfile.ZipFile(file, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("current.json", canonical_json(sample_backup()))
        loaded = load_legacy_backup_file(file)
        self.assertEqual(loaded["type"], "borion-account-backup")

    def test_content_dispatcher_rejects_random_file_even_if_named_zip_or_rar(self):
        for name in ("fake.zip", "fake.rar", "fake.json"):
            file = self.root / name
            file.write_bytes(b"not borion at all")
            with self.assertRaises(ValidationError):
                load_legacy_backup_file(file)

    def test_delete_entity_checks_stale_revision_before_missing_noop(self):
        self.db.import_legacy_backup(sample_backup())
        stale = self.db.get_profile_revision("p1")
        data = self.db.load_profile_data("p1")
        data["transacoes"][0]["nome"] = "revision advanced"
        saved = self.db.save_profile_data("p1", data, expected_revision=stale)
        current = saved["revision"]
        with self.assertRaises(ConflictError):
            self.db.delete_entity("p1", ("transacoes",), "definitely-missing", expected_revision=stale)
        self.assertEqual(self.db.get_profile_revision("p1"), current)
        self.assertFalse(self.db.delete_entity("p1", ("transacoes",), "definitely-missing", expected_revision=current))
        self.assertEqual(self.db.get_profile_revision("p1"), current)

    def test_real_rar4_store_imports_without_external_extractor(self):
        raw = canonical_json(sample_backup()).encode("utf-8")
        archive = self.root / "real-store.rar"
        archive.write_bytes(make_rar4_store([("backup.json", raw)]))
        loaded = load_legacy_rar_archive(archive)
        self.assertEqual(canonical_json(loaded), canonical_json(sample_backup()))
        capability = rar_import_capability()
        self.assertTrue(capability["storedAvailable"])

    def test_real_rar4_duplicate_casefold_member_is_rejected(self):
        raw = canonical_json(sample_backup()).encode("utf-8")
        archive = self.root / "duplicate.rar"
        archive.write_bytes(make_rar4_store([("Backup.json", raw), ("backup.JSON", raw)]))
        with self.assertRaises(ValidationError):
            load_legacy_rar_archive(archive)

    def test_real_rar4_traversal_member_is_rejected(self):
        raw = canonical_json(sample_backup()).encode("utf-8")
        archive = self.root / "traversal.rar"
        archive.write_bytes(make_rar4_store([("../backup.json", raw)]))
        with self.assertRaises(ValidationError):
            load_legacy_rar_archive(archive)

    def test_real_rar4_corrupt_member_crc_is_rejected(self):
        raw = canonical_json(sample_backup()).encode("utf-8")
        archive = self.root / "bad-crc.rar"
        archive.write_bytes(make_rar4_store([("backup.json", raw, 0x12345678)]))
        with self.assertRaises(ValidationError):
            load_legacy_rar_archive(archive)

    def test_libarchive_rar_reader_real_fixture_when_available(self):
        capability = rar_import_capability()
        if not capability.get("libarchive", {}).get("available"):
            self.skipTest("libarchive RAR reader not available in this runtime")
        from core.borion_core import _read_rar_members_libarchive
        raw = canonical_json(sample_backup()).encode("utf-8")
        archive = self.root / "libarchive-real.rar"
        archive.write_bytes(make_rar4_store([("backup.json", raw)]))
        extracted = _read_rar_members_libarchive(archive, {"backup.json"})
        self.assertEqual(extracted["backup.json"], raw)

    def test_real_rar5_store_imports_without_external_extractor(self):
        raw = canonical_json(sample_backup()).encode("utf-8")
        archive = self.root / "real-rar5-store.rar"
        archive.write_bytes(make_rar5_store([("backup.json", raw)]))
        loaded = load_legacy_rar_archive(archive)
        self.assertEqual(canonical_json(loaded), canonical_json(sample_backup()))
        import rarfile
        with rarfile.RarFile(str(archive)) as rf:
            info = rf.infolist()[0]
            self.assertEqual(info.filename, "backup.json")
            self.assertEqual(info.compress_type, rarfile.RAR_M0)
            self.assertEqual(rf.read(info), raw)

    def test_real_rar5_corrupt_member_crc_is_rejected(self):
        raw = canonical_json(sample_backup()).encode("utf-8")
        archive = self.root / "real-rar5-bad-crc.rar"
        archive.write_bytes(make_rar5_store([("backup.json", raw, 0x12345678)]))
        with self.assertRaises(ValidationError):
            load_legacy_rar_archive(archive)

    def test_libarchive_rar5_reader_real_fixture_when_available(self):
        capability = rar_import_capability()
        if not capability.get("libarchive", {}).get("available") or not capability.get("libarchive", {}).get("rar5"):
            self.skipTest("libarchive RAR5 reader not available in this runtime")
        from core.borion_core import _read_rar_members_libarchive
        raw = canonical_json(sample_backup()).encode("utf-8")
        archive = self.root / "libarchive-rar5-real.rar"
        archive.write_bytes(make_rar5_store([("backup.json", raw)]))
        extracted = _read_rar_members_libarchive(archive, {"backup.json"})
        self.assertEqual(extracted["backup.json"], raw)

    def test_rar_capability_is_explicit_and_missing_backend_fails_with_actionable_reason(self):
        capability = rar_import_capability()
        self.assertIn("available", capability)
        self.assertIn("parser", capability)
        if not capability["available"]:
            self.assertTrue(capability.get("reason"))
            # No valid RAR fixture is manufactured here; this environment currently
            # lacks UnRAR/7-Zip/bsdtar. The capability must say so rather than claim support.

    def test_import_dispatcher_does_not_modify_database_when_source_is_unrecognized(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.export_legacy_snapshot()["dataByProfile"])
        file = self.root / "garbage.rar"
        file.write_bytes(b"Rar!not-a-valid-container")
        with self.assertRaises(ValidationError):
            import_legacy_backup_file(file, self.db)
        self.assertEqual(canonical_json(self.db.export_legacy_snapshot()["dataByProfile"]), before)

    def _rewrite_borion_archive(self, source: Path, destination: Path, *, mutate_manifest=None, mutate_db=None):
        with zipfile.ZipFile(source, "r") as z:
            manifest = json.loads(z.read("manifest.json"))
            db_bytes = z.read("database/borion.sqlite")
        db_temp = self.root / f"archive-edit-{destination.stem}.sqlite"
        db_temp.write_bytes(db_bytes)
        if mutate_db is not None:
            mutate_db(db_temp)
        db_bytes = db_temp.read_bytes()
        if mutate_manifest is not None:
            mutate_manifest(manifest)
        # Recalculate all *outer* archive hashes so the test proves logical
        # consistency checks rather than simple ZIP tamper detection.
        manifest["database"]["sha256"] = sha256_bytes(db_bytes)
        manifest["database"]["size"] = len(db_bytes)
        manifest_bytes = (canonical_json(manifest) + "\n").encode("utf-8")
        hashes = {
            "manifest.json": sha256_bytes(manifest_bytes),
            "database/borion.sqlite": sha256_bytes(db_bytes),
        }
        with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", manifest_bytes)
            z.writestr("database/borion.sqlite", db_bytes)
            z.writestr("integrity/hashes.json", canonical_json(hashes) + "\n")
        return destination

    def test_borion_validator_rejects_manifest_counts_even_when_outer_hashes_are_recomputed(self):
        self.db.import_legacy_backup(sample_backup())
        good = self.root / "good-counts.borion"
        bad = self.root / "bad-counts.borion"
        self.db.create_borion_backup(good)
        self._rewrite_borion_archive(
            good, bad,
            mutate_manifest=lambda m: m["recordCounts"].__setitem__("transactions", int(m["recordCounts"]["transactions"]) + 1),
        )
        with self.assertRaises(IntegrityError):
            validate_borion_archive(bad)

    def test_borion_validator_rejects_manifest_database_schema_mismatch_even_with_valid_hashes(self):
        self.db.import_legacy_backup(sample_backup())
        good = self.root / "good-schema.borion"
        bad = self.root / "bad-schema.borion"
        self.db.create_borion_backup(good)
        self._rewrite_borion_archive(good, bad, mutate_manifest=lambda m: m.__setitem__("schemaVersion", SCHEMA_VERSION - 1))
        with self.assertRaises(IntegrityError):
            validate_borion_archive(bad)

    def test_borion_validator_rejects_canonical_payload_corruption_even_when_archive_hashes_are_recomputed(self):
        self.db.import_legacy_backup(sample_backup())
        good = self.root / "good-payload.borion"
        bad = self.root / "bad-payload.borion"
        self.db.create_borion_backup(good)
        def corrupt_payload(db_path: Path):
            c = sqlite3.connect(db_path)
            try:
                raw = c.execute("SELECT raw_json FROM profile_payloads WHERE profile_id='p1'").fetchone()[0]
                obj = json.loads(raw)
                obj["transacoes"][0]["valor"] = 999999.99
                # Deliberately DO NOT update profile_payloads.sha256. The archive
                # itself is then re-hashed correctly by _rewrite_borion_archive.
                c.execute("UPDATE profile_payloads SET raw_json=? WHERE profile_id='p1'", (canonical_json(obj),))
                c.commit()
            finally:
                c.close()
        self._rewrite_borion_archive(good, bad, mutate_db=corrupt_payload)
        with self.assertRaises(IntegrityError):
            validate_borion_archive(bad)

    def test_health_report_is_read_only_structural_and_matches_live_database(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.export_legacy_snapshot())
        report = dispatch_desktop_command(self.db, "desktop_health_check")
        after = canonical_json(self.db.export_legacy_snapshot())
        self.assertTrue(report["ok"])
        self.assertEqual(report["schemaVersion"], SCHEMA_VERSION)
        self.assertEqual(report["profileCount"], 2)
        self.assertEqual(len(report["profiles"]), 2)
        self.assertTrue(all(p["canonicalHashOk"] for p in report["profiles"]))
        self.assertEqual(before, after)
        # Diagnostics may expose ids/counts/hashes, never raw financial values/names.
        encoded = canonical_json(report)
        self.assertNotIn("Salário", encoded)
        self.assertNotIn("4000.1", encoded)

    def test_all_mutating_ipc_requires_expected_revision_and_stale_profile_delete_creates_no_backup(self):
        self.db.import_legacy_backup(sample_backup())
        with self.assertRaises(ValidationError):
            dispatch_desktop_command(self.db, "desktop_save_profile", {"profileId":"p1", "data":self.db.load_profile_data("p1")})
        with self.assertRaises(ValidationError):
            dispatch_desktop_command(self.db, "desktop_account_create", {"profileId":"p1", "item":{"id":"no-cas"}})
        with self.assertRaises(ValidationError):
            dispatch_desktop_command(self.db, "desktop_apply_compound", {"profileId":"p1", "operations":[{"action":"create","path":"estornos","item":{"id":"no-cas-est"}}]})
        backup_dir = self.root / "delete-cas"
        rev = self.db.get_profile_revision("p1")
        current = self.db.load_profile_data("p1")
        current["transacoes"][0]["nome"] = "new revision"
        self.db.save_profile_data("p1", current, expected_revision=rev)
        with self.assertRaises(ConflictError):
            dispatch_desktop_command(
                self.db, "desktop_delete_profile",
                {"profileId":"p1", "reason":"stale", "expectedRevision":rev},
                profile_delete_backup_dir=backup_dir,
            )
        self.assertTrue(self.db.conn.execute("SELECT 1 FROM profiles WHERE id='p1'").fetchone())
        self.assertFalse(backup_dir.exists() and any(backup_dir.iterdir()))

    def test_two_live_database_connections_cannot_lost_update_with_revision_cas(self):
        self.db.import_legacy_backup(sample_backup())
        db2 = BorionDatabase(self.db_path)
        try:
            revision = self.db.get_profile_revision("p1")
            first = self.db.load_profile_data("p1")
            second = db2.load_profile_data("p1")
            first["transacoes"][0]["nome"] = "writer-one"
            second["transacoes"][0]["nome"] = "writer-two-stale"
            committed = self.db.save_profile_data("p1", first, expected_revision=revision)
            self.assertEqual(committed["revision"], revision + 1)
            with self.assertRaises(ConflictError):
                db2.save_profile_data("p1", second, expected_revision=revision)
            self.assertEqual(db2.load_profile_data("p1")["transacoes"][0]["nome"], "writer-one")
        finally:
            db2.close()

    def test_post_commit_rollback_refuses_to_clobber_concurrent_newer_revision(self):
        self.db.import_legacy_backup(copy.deepcopy(sample_backup()))
        before = self.db.load_profile_data("p1")
        outer = copy.deepcopy(before)
        outer.setdefault("notes", {}).setdefault("items", []).append({"id":"outer","text":"outer"})
        original_integrity = self.db.integrity_check
        triggered = {"done": False}
        def fail_after_concurrent_commit():
            if not triggered["done"]:
                triggered["done"] = True
                other = BorionDatabase(self.db_path)
                try:
                    newer = other.load_profile_data("p1")
                    newer.setdefault("notes", {}).setdefault("items", []).append({"id":"newer","text":"newer"})
                    other.save_profile_data("p1", newer, expected_revision=other.get_profile_revision("p1"))
                finally:
                    other.close()
                return "simulated-post-commit-failure"
            return original_integrity()
        self.db.integrity_check = fail_after_concurrent_commit
        with self.assertRaises(IntegrityError) as ctx:
            self.db.save_profile_data("p1", outer, expected_revision=self.db.get_profile_revision("p1"))
        self.assertIn("rollback was refused", str(ctx.exception))
        self.db.integrity_check = original_integrity
        durable = self.db.load_profile_data("p1")
        ids = {str(x.get("id")) for x in durable.get("notes", {}).get("items", []) if isinstance(x, dict)}
        self.assertIn("newer", ids, "newer concurrent commit must survive failed older post-commit validation")
        self.assertGreaterEqual(self.db.get_profile_revision("p1"), 3)

    def test_backup_restore_roundtrip_preserves_revisions_tombstones_and_compound_audit(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        result = self.db.apply_compound_operations(
            "p1",
            [
                {"action":"create","path":"estornos","item":{"id":"round-est","valor":1.23}},
                {"action":"delete","path":"bens","entityId":"asset1"},
            ],
            kind="roundtrip-audit",
            expected_revision=rev,
        )
        self.assertEqual(result["revision"], rev + 1)
        before_snapshot = self.db.load_account_snapshot()
        before_tombstones = [tuple(r) for r in self.db.conn.execute(
            "SELECT profile_id,collection_path,entity_id,raw_sha256 FROM entity_tombstones ORDER BY profile_id,collection_path,entity_id"
        )]
        before_audit = [tuple(r) for r in self.db.conn.execute(
            "SELECT profile_id,kind,operation_count,before_sha256,after_sha256 FROM compound_operations ORDER BY operation_id"
        )]
        archive = self.root / "roundtrip-full.borion"
        self.db.create_borion_backup(archive)
        target = self.root / "restored-roundtrip.sqlite"
        restore_borion_archive(archive, target)
        restored = BorionDatabase(target)
        try:
            self.assertEqual(canonical_json(restored.load_account_snapshot()), canonical_json(before_snapshot))
            self.assertEqual([tuple(r) for r in restored.conn.execute(
                "SELECT profile_id,collection_path,entity_id,raw_sha256 FROM entity_tombstones ORDER BY profile_id,collection_path,entity_id"
            )], before_tombstones)
            self.assertEqual([tuple(r) for r in restored.conn.execute(
                "SELECT profile_id,kind,operation_count,before_sha256,after_sha256 FROM compound_operations ORDER BY operation_id"
            )], before_audit)
            self.assertTrue(restored.health_report()["ok"])
        finally:
            restored.close()

    def test_explicit_deleted_profile_restore_recovers_exact_payload_and_revision_from_verified_backup(self):
        self.db.import_legacy_backup(sample_backup())
        original_data = self.db.load_profile_data("p1")
        original_revision = self.db.get_profile_revision("p1")
        backup_dir = self.root / "profile-recovery"
        deleted = self.db.delete_profile("p1", backup_dir, expected_revision=original_revision, reason="recovery-test")
        tombstone_id = self.db.conn.execute(
            "SELECT tombstone_id FROM profile_tombstones WHERE profile_id='p1' ORDER BY deleted_at DESC LIMIT 1"
        ).fetchone()[0]
        self.assertIsNone(self.db.conn.execute("SELECT 1 FROM profiles WHERE id='p1'").fetchone())
        restored = dispatch_desktop_command(self.db, "desktop_restore_deleted_profile", {"tombstoneId":tombstone_id})
        self.assertTrue(restored["ok"])
        self.assertEqual(restored["revision"], original_revision)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), canonical_json(original_data))
        self.assertEqual(self.db.get_profile_revision("p1"), original_revision)
        self.assertTrue(self.db.health_report()["ok"])
        self.assertTrue(restored["tombstoneConsumed"])
        self.assertIsNone(self.db.conn.execute("SELECT 1 FROM profile_tombstones WHERE tombstone_id=?", (tombstone_id,)).fetchone())
        marker = self.db._meta_get("lastProfileRestore", {})
        self.assertEqual(marker.get("tombstoneId"), tombstone_id)
        self.assertEqual(marker.get("payloadSha256"), sha256_bytes(canonical_json(original_data).encode("utf-8")))
        self.assertEqual(Path(deleted["backup"]), Path(restored["backup"]))

    def test_deleted_profile_restore_blocks_missing_backup_and_duplicate_restore(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        deleted = self.db.delete_profile("p1", self.root / "restore-block", expected_revision=rev)
        tombstone_id = self.db.conn.execute(
            "SELECT tombstone_id FROM profile_tombstones WHERE profile_id='p1' ORDER BY deleted_at DESC LIMIT 1"
        ).fetchone()[0]
        backup = Path(deleted["backup"])
        backup.unlink()
        with self.assertRaises(ValidationError):
            self.db.restore_deleted_profile(tombstone_id)
        self.assertIsNone(self.db.conn.execute("SELECT 1 FROM profiles WHERE id='p1'").fetchone())
        # Recreate a clean delete/restore sequence and prove the same tombstone
        # cannot restore over an existing profile.
        self.db.import_legacy_backup(sample_backup())
        rev2 = self.db.get_profile_revision("p1")
        deleted2 = self.db.delete_profile("p1", self.root / "restore-dup", expected_revision=rev2)
        tombstone2 = self.db.conn.execute(
            "SELECT tombstone_id FROM profile_tombstones WHERE profile_id='p1' ORDER BY deleted_at DESC LIMIT 1"
        ).fetchone()[0]
        # Replace the pre-delete archive with a newly valid archive containing the
        # same finance payload but tampered profile metadata. Payload-only binding
        # must not be enough to authorize restore.
        original_archive = Path(deleted2["backup"]); original_bytes = original_archive.read_bytes()
        tampered_db = self.root / "tampered-profile-metadata.sqlite"
        restore_borion_archive(original_archive, tampered_db)
        tc = sqlite3.connect(tampered_db)
        try:
            raw = json.loads(tc.execute("SELECT raw_json FROM profiles WHERE id='p1'").fetchone()[0])
            raw["name"] = "TAMPERED"
            tc.execute("UPDATE profiles SET name=?,raw_json=? WHERE id='p1'", ("TAMPERED", canonical_json(raw)))
            tc.commit()
        finally: tc.close()
        tampered_archive = self.root / "tampered-profile-metadata.borion"
        create_borion_archive_from_sqlite(tampered_db, tampered_archive, backup_type="pre-profile-delete")
        original_archive.write_bytes(tampered_archive.read_bytes())
        with self.assertRaises(IntegrityError): self.db.restore_deleted_profile(tombstone2)
        original_archive.write_bytes(original_bytes)
        first = self.db.restore_deleted_profile(tombstone2)
        retry = self.db.restore_deleted_profile(tombstone2)
        self.assertEqual(retry, first, "lost-response retry must be idempotent while the restored payload is unchanged")
        changed = self.db.load_profile_data("p1"); changed.setdefault("notes", {}).setdefault("items", []).append({"id":"after-restore","text":"changed"})
        self.db.save_profile_data("p1", changed, expected_revision=self.db.get_profile_revision("p1"))
        with self.assertRaises(ValidationError): self.db.restore_deleted_profile(tombstone2)
        self.assertTrue(Path(deleted2["backup"]).exists())

    def test_restore_receipt_is_tombstone_specific_across_multiple_restores(self):
        self.db.import_legacy_backup(copy.deepcopy(sample_backup()))
        backup_dir = self.root / "receipt-recovery"
        self.db.delete_profile("p1", backup_dir, expected_revision=self.db.get_profile_revision("p1"))
        t1 = str(self.db.conn.execute(
            "SELECT tombstone_id FROM profile_tombstones WHERE profile_id='p1' ORDER BY deleted_at DESC LIMIT 1"
        ).fetchone()[0])
        first = self.db.restore_deleted_profile(t1)
        self.assertTrue(first["tombstoneConsumed"])
        self.db.delete_profile("p2", backup_dir, expected_revision=self.db.get_profile_revision("p2"))
        t2 = str(self.db.conn.execute(
            "SELECT tombstone_id FROM profile_tombstones WHERE profile_id='p2' ORDER BY deleted_at DESC LIMIT 1"
        ).fetchone()[0])
        self.db.restore_deleted_profile(t2)
        # lastProfileRestore now points to t2. Retrying t1 must still succeed from
        # the durable tombstone-specific receipt created by the first restore.
        retry = self.db.restore_deleted_profile(t1)
        self.assertTrue(retry["ok"])
        self.assertEqual(retry["tombstoneId"], t1)
        self.assertEqual(retry["profileId"], "p1")
        receipt = self.db._meta_get(f"profileRestoreReceipt:{t1}", {})
        self.assertEqual(receipt.get("profileId"), "p1")

    def test_deleted_profile_listing_can_deep_verify_recovery_binding(self):
        self.db.import_legacy_backup(copy.deepcopy(sample_backup()))
        recovery = self.root / "deep-list-recovery"
        self.db.delete_profile("p1", recovery, expected_revision=self.db.get_profile_revision("p1"))
        normal = self.db.list_deleted_profiles(10)
        item = next(x for x in normal if x["profileId"] == "p1")
        self.assertFalse(item["backupVerified"], "normal listing must stay cheap")
        verified = self.db.list_deleted_profiles(10, verify_profile_id="p1")
        item = next(x for x in verified if x["profileId"] == "p1")
        self.assertTrue(item["backupAvailable"]); self.assertTrue(item["backupVerified"])
        # Corrupt the archive after delete. Existence alone remains true, but the
        # deep recovery proof must fail closed.
        backup = Path(self.db.conn.execute("SELECT backup_path FROM profile_tombstones WHERE profile_id='p1'").fetchone()[0])
        raw = bytearray(backup.read_bytes()); raw[len(raw)//2] ^= 0x01; backup.write_bytes(raw)
        broken = self.db.list_deleted_profiles(10, verify_profile_id="p1")
        item = next(x for x in broken if x["profileId"] == "p1")
        self.assertTrue(item["backupAvailable"]); self.assertFalse(item["backupVerified"])

    def test_deleted_profile_listing_exposes_recovery_metadata_not_financial_payload(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        self.db.delete_profile("p1", self.root / "list-recovery", expected_revision=rev, reason="user-request")
        listing = dispatch_desktop_command(self.db, "desktop_list_deleted_profiles", {"limit":10})
        self.assertTrue(listing["ok"])
        item = next(x for x in listing["items"] if x["profileId"] == "p1")
        self.assertEqual(item["name"], "Pedro")
        self.assertEqual(item["reason"], "user-request")
        self.assertTrue(item["backupAvailable"])
        self.assertEqual(len(item["payloadSha256"]), 64)
        encoded = canonical_json(listing)
        self.assertNotIn("Salário", encoded)
        self.assertNotIn("4000.1", encoded)
        self.assertNotIn("payload_raw_json", encoded)

    def test_archive_security_blocks_windows_drive_paths_and_duplicate_member_names(self):
        payload_bytes = json.dumps(sample_backup(), ensure_ascii=False).encode("utf-8")
        drive_zip = self.root / "drive-path.zip"
        with zipfile.ZipFile(drive_zip, "w") as z:
            z.writestr("C:/escape/current.json", payload_bytes)
        with self.assertRaises(ValidationError):
            load_legacy_backup_archive(drive_zip)

        import warnings
        duplicate_zip = self.root / "duplicate.zip"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(duplicate_zip, "w") as z:
                z.writestr("current.json", payload_bytes)
                z.writestr("CURRENT.JSON", payload_bytes)
        with self.assertRaises(ValidationError):
            load_legacy_backup_archive(duplicate_zip)

    def test_borion_validator_blocks_duplicate_required_member_even_if_contents_match(self):
        self.db.import_legacy_backup(sample_backup())
        good = self.root / "dup-good.borion"
        bad = self.root / "dup-bad.borion"
        self.db.create_borion_backup(good)
        with zipfile.ZipFile(good, "r") as z:
            entries = [(i.filename, z.read(i)) for i in z.infolist()]
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(bad, "w", compression=zipfile.ZIP_DEFLATED) as z:
                for name, raw in entries:
                    z.writestr(name, raw)
                z.writestr("MANIFEST.JSON", dict(entries)["manifest.json"])
        with self.assertRaises(ValidationError):
            validate_borion_archive(bad)

    def test_roundtrip_comparator_detects_non_collection_config_sync_and_unknown_payload_drift(self):
        src = sample_backup()
        exported = copy.deepcopy(src)
        exported["dataByProfile"]["p1"]["uiPreferences"]["reserveViewMode"] = "rows"
        report = compare_legacy_roundtrip(src, exported)
        self.assertFalse(report["ok"])
        self.assertTrue(any(e["kind"] == "profile_payload" for e in report["errors"]))

        exported = copy.deepcopy(src)
        exported["config"]["customConfig"] = "changed"
        report = compare_legacy_roundtrip(src, exported)
        self.assertFalse(report["ok"])
        self.assertTrue(any(e["kind"] == "account_config" for e in report["errors"]))

        exported = copy.deepcopy(src)
        exported["__syncMeta640"]["accountEverHadProfiles"] = False
        report = compare_legacy_roundtrip(src, exported)
        self.assertFalse(report["ok"])
        self.assertTrue(any(e["kind"] == "sync_metadata" for e in report["errors"]))

        exported = copy.deepcopy(src)
        exported["rootFutureMetadata"] = {"must":"not appear silently"}
        report = compare_legacy_roundtrip(src, exported)
        self.assertFalse(report["ok"])
        self.assertTrue(any(e["kind"] == "root_metadata" for e in report["errors"]))

    def test_destructive_account_import_starts_new_entity_audit_generation_but_preserves_profile_recovery_evidence(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        self.db.apply_compound_operations(
            "p1", [{"action":"delete","path":"bens","entityId":"asset1"}],
            kind="old-generation", expected_revision=rev,
        )
        # Delete p2 as well to seed profile_tombstones, then import a clean account.
        self.db.delete_profile("p2", self.root / "old-generation-delete", expected_revision=self.db.get_profile_revision("p2"))
        self.assertGreater(self.db.conn.execute("SELECT COUNT(*) FROM entity_tombstones").fetchone()[0], 0)
        self.assertGreater(self.db.conn.execute("SELECT COUNT(*) FROM profile_tombstones").fetchone()[0], 0)
        self.assertGreater(self.db.conn.execute("SELECT COUNT(*) FROM compound_operations").fetchone()[0], 0)
        self.db.import_legacy_backup(sample_backup())
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM entity_tombstones").fetchone()[0], 0)
        self.assertGreater(self.db.conn.execute("SELECT COUNT(*) FROM profile_tombstones").fetchone()[0], 0)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM compound_operations").fetchone()[0], 0)
        self.assertEqual({p["id"] for p in self.db.list_profiles()}, {"p1","p2"})
        # Reintroduced profile is no longer offered as a recoverable deletion even
        # though the immutable recovery evidence remains in the audit table.
        self.assertFalse(any(x["profileId"] == "p2" for x in self.db.list_deleted_profiles()))

    def test_failed_destructive_account_import_rolls_back_old_audit_generation_too(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        self.db.apply_compound_operations(
            "p1", [{"action":"delete","path":"bens","entityId":"asset1"}],
            kind="must-survive-failed-import", expected_revision=rev,
        )
        before_tombstones = [tuple(r) for r in self.db.conn.execute(
            "SELECT tombstone_id,profile_id,collection_path,entity_id,raw_sha256 FROM entity_tombstones ORDER BY tombstone_id"
        )]
        before_ops = [tuple(r) for r in self.db.conn.execute(
            "SELECT operation_id,profile_id,kind,before_sha256,after_sha256 FROM compound_operations ORDER BY operation_id"
        )]
        def fail(name):
            if name == "after_clear":
                raise RuntimeError("forced account-generation failure")
        with self.assertRaises(RuntimeError):
            self.db.import_legacy_backup(sample_backup(), failure_injector=fail)
        self.assertEqual([tuple(r) for r in self.db.conn.execute(
            "SELECT tombstone_id,profile_id,collection_path,entity_id,raw_sha256 FROM entity_tombstones ORDER BY tombstone_id"
        )], before_tombstones)
        self.assertEqual([tuple(r) for r in self.db.conn.execute(
            "SELECT operation_id,profile_id,kind,before_sha256,after_sha256 FROM compound_operations ORDER BY operation_id"
        )], before_ops)

    def test_save_profiles_cannot_create_metadata_only_ghost_profile(self):
        self.db.import_legacy_backup(sample_backup())
        before_profiles = canonical_json(self.db.list_profiles())
        before_payload_count = self.db.conn.execute("SELECT COUNT(*) FROM profile_payloads").fetchone()[0]
        with self.assertRaises(ValidationError):
            dispatch_desktop_command(self.db, "desktop_save_profiles", {
                "profiles": self.db.list_profiles() + [{"id":"ghost-profile","name":"Ghost"}]
            })
        self.assertEqual(canonical_json(self.db.list_profiles()), before_profiles)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM profile_payloads").fetchone()[0], before_payload_count)
        self.assertTrue(self.db.health_report()["ok"])

    def test_legacy_duplicate_entity_ids_are_preserved_but_targeted_mutation_is_fail_closed(self):
        payload = sample_backup()
        payload["dataByProfile"]["p1"]["estornos"] = [
            {"id":"dup-est","valor":1.00,"note":"first"},
            {"id":"dup-est","valor":2.00,"note":"second"},
        ]
        # Generic normalized index suffixes the duplicate for audit/query purposes,
        # while canonical payload remains byte-for-byte semantically preserved.
        self.db.import_legacy_backup(copy.deepcopy(payload))
        self.assertEqual(self.db.load_profile_data("p1")["estornos"], payload["dataByProfile"]["p1"]["estornos"])
        preview = build_legacy_import_preview(payload)
        p1 = next(p for p in preview["profiles"] if p["id"] == "p1")
        self.assertEqual(p1["duplicateIds"]["estornos"], ["dup-est"])
        rev = self.db.get_profile_revision("p1")
        before = canonical_json(self.db.load_profile_data("p1"))
        with self.assertRaises(ValidationError):
            self.db.update_entity("p1", ("estornos",), "dup-est", {"valor":9}, expected_revision=rev)
        with self.assertRaises(ValidationError):
            self.db.delete_entity("p1", ("estornos",), "dup-est", expected_revision=rev)
        with self.assertRaises(ValidationError):
            self.db.apply_compound_operations("p1", [
                {"action":"update","path":"estornos","entityId":"dup-est","patch":{"valor":9}}
            ], expected_revision=rev)
        self.assertEqual(self.db.get_profile_revision("p1"), rev)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before)

    def test_canonical_json_and_money_reject_nonfinite_or_invalid_values(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValidationError):
                canonical_json({"value": value})
            with self.assertRaises(ValidationError):
                money_to_cents(value)
        for value in ("NaN", "Infinity", "-Infinity", "not-money", True):
            with self.assertRaises(ValidationError):
                money_to_cents(value)

    def test_strict_json_rejects_duplicate_keys_and_invalid_utf8(self):
        self.assertEqual(strict_json_loads('{"a":1,"nested":{"b":2}}'), {"a":1,"nested":{"b":2}})
        for raw in (
            '{"a":1,"a":2}',
            '{"outer":{"x":1,"x":2}}',
            b'{"x":"\xff"}',
            r'{"x":"\ud800"}',
            '{"x":1e10000}',
            '[' * 140 + '0' + ']' * 140,
        ):
            with self.assertRaises(ValidationError):
                strict_json_loads(raw, label="test-json")
        with self.assertRaises(ValidationError):
            canonical_json({"x":"\ud800"})

    def test_ipc_rejects_ambiguous_payload_ids_limits_and_revision_types(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        before = canonical_json(self.db.load_profile_data("p1"))
        with self.assertRaises(ValidationError):
            dispatch_desktop_command(self.db, "desktop_health_check", [])
        for bad_revision in (str(rev), True, float(rev), -1, 9_007_199_254_740_992):
            with self.assertRaises(ValidationError):
                dispatch_desktop_command(self.db, "desktop_transaction_delete", {
                    "profileId":"p1", "entityId":"tx1a", "expectedRevision":bad_revision,
                })
        with self.assertRaises(ValidationError):
            dispatch_desktop_command(self.db, "desktop_transaction_delete", {
                "profileId":1, "entityId":"tx1a", "expectedRevision":rev,
            })
        with self.assertRaises(ValidationError):
            dispatch_desktop_command(self.db, "desktop_transaction_delete", {
                "profileId":"p1", "entityId":123, "expectedRevision":rev,
            })
        with self.assertRaises(ValidationError):
            dispatch_desktop_command(self.db, "desktop_list_compound_operations", {"profileId":"p1", "limit":"10"})
        with self.assertRaises(ValidationError):
            dispatch_desktop_command(self.db, "desktop_create_backup", {"reason":{"not":"a-string"}}, manual_backup_dir=self.root / "manual")
        self.assertEqual(self.db.get_profile_revision("p1"), rev)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before)

    def test_startup_blocks_rehashed_but_noncanonical_profile_payload(self):
        self.db.import_legacy_backup(sample_backup())
        self.db.close()
        raw = sqlite3.connect(self.db_path)
        try:
            canonical = raw.execute("SELECT raw_json FROM profile_payloads WHERE profile_id='p1'").fetchone()[0]
            obj = json.loads(canonical)
            noncanonical = json.dumps(obj, ensure_ascii=False, sort_keys=False, indent=2)
            self.assertNotEqual(noncanonical, canonical)
            raw.execute(
                "UPDATE profile_payloads SET raw_json=?,sha256=? WHERE profile_id='p1'",
                (noncanonical, sha256_bytes(noncanonical.encode("utf-8"))),
            )
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(IntegrityError):
            BorionDatabase(self.db_path)
        self.db = BorionDatabase(self.root / "replacement-after-noncanonical.sqlite")

    def test_borion_validator_streams_sqlite_member_instead_of_zip_read_all(self):
        self.db.import_legacy_backup(sample_backup())
        archive = self.root / "streaming-validation.borion"
        self.db.create_borion_backup(archive)
        original_read = zipfile.ZipFile.read
        def guarded_read(z, name, *args, **kwargs):
            if str(name).replace("\\", "/") == "database/borion.sqlite":
                raise AssertionError("validator attempted monolithic database read")
            return original_read(z, name, *args, **kwargs)
        with patch.object(zipfile.ZipFile, "read", guarded_read):
            manifest = validate_borion_archive(archive)
        self.assertEqual(manifest["profileCount"], 2)

    def test_restore_streams_and_rehashes_archive_after_validation(self):
        self.db.import_legacy_backup(sample_backup())
        archive = self.root / "toctou-source.borion"
        self.db.create_borion_backup(archive)
        import core.borion_core as coremod
        original_validate = coremod.validate_borion_archive
        tampered = {"done": False}
        def validate_then_tamper(path):
            manifest = original_validate(path)
            if not tampered["done"] and Path(path) == archive:
                tampered["done"] = True
                with zipfile.ZipFile(archive, "r") as zin:
                    entries = [(info.filename, zin.read(info)) for info in zin.infolist()]
                rewritten = []
                for name, raw in entries:
                    if name == "database/borion.sqlite":
                        raw = bytearray(raw); raw[len(raw)//2] ^= 1; raw = bytes(raw)
                    rewritten.append((name, raw))
                with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                    for name, raw in rewritten:
                        zout.writestr(name, raw)
            return manifest
        target = self.root / "toctou-target.sqlite"
        with patch("core.borion_core.validate_borion_archive", side_effect=validate_then_tamper):
            with self.assertRaises(IntegrityError):
                restore_borion_archive(archive, target)
        self.assertFalse(target.exists())

    def test_backup_destination_cannot_collide_with_database_or_sidecars(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.load_account_snapshot())
        for dangerous in (self.db_path, Path(str(self.db_path) + "-wal"), Path(str(self.db_path) + "-shm")):
            with self.assertRaises(ValidationError):
                self.db.create_borion_backup(dangerous)
        self.assertEqual(canonical_json(self.db.load_account_snapshot()), before)
        self.assertEqual(self.db.integrity_check(), "ok")

    def test_new_backup_is_validated_before_replacing_existing_destination(self):
        self.db.import_legacy_backup(sample_backup())
        destination = self.root / "keep-existing.borion"
        destination.write_bytes(b"KNOWN-OLD-BACKUP-BYTES")
        import core.borion_core as coremod
        original_validate = coremod.validate_borion_archive
        def reject_temp(path):
            if str(path).endswith(".tmp"):
                raise IntegrityError("forced final archive validation failure")
            return original_validate(path)
        with patch("core.borion_core.validate_borion_archive", side_effect=reject_temp):
            with self.assertRaises(IntegrityError):
                self.db.create_borion_backup(destination)
        self.assertEqual(destination.read_bytes(), b"KNOWN-OLD-BACKUP-BYTES")
        self.assertFalse(destination.with_suffix(destination.suffix + ".tmp").exists())

    def test_corrupt_wal_frame_checksum_is_blocked_and_wal_preserved(self):
        self.db.close()
        script = (
            "import sqlite3,sys,os\n"
            "p=sys.argv[1]\n"
            "c=sqlite3.connect(p)\n"
            "c.execute('PRAGMA journal_mode=WAL')\n"
            "c.execute('PRAGMA wal_autocheckpoint=0')\n"
            "c.execute('CREATE TABLE IF NOT EXISTS wal_test(x)')\n"
            "c.executemany('INSERT INTO wal_test VALUES(?)',[(i,) for i in range(1000)])\n"
            "c.commit()\n"
            "os._exit(0)\n"
        )
        subprocess.run([sys.executable, "-c", script, str(self.db_path)], check=True)
        wal = Path(str(self.db_path) + "-wal")
        data = bytearray(wal.read_bytes())
        self.assertGreater(len(data), 128)
        data[-100] ^= 0x01
        wal.write_bytes(data)
        before = wal.read_bytes()
        with self.assertRaises(IntegrityError):
            validate_existing_wal_structure(self.db_path)
        self.assertEqual(wal.read_bytes(), before)
        with self.assertRaises(IntegrityError):
            BorionDatabase(self.db_path)
        self.assertEqual(wal.read_bytes(), before)
        # Keep tearDown safe without allowing SQLite to touch the damaged evidence.
        self.db = BorionDatabase(self.root / "replacement-after-wal-corruption.sqlite")

    def test_deleted_profile_restore_streams_sqlite_member(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        self.db.delete_profile("p1", self.root / "stream-delete", expected_revision=rev)
        tombstone = self.db.conn.execute(
            "SELECT tombstone_id FROM profile_tombstones WHERE profile_id='p1' ORDER BY deleted_at DESC LIMIT 1"
        ).fetchone()[0]
        original_read = zipfile.ZipFile.read
        def guarded_read(z, name, *args, **kwargs):
            if str(name).replace("\\", "/") == "database/borion.sqlite":
                raise AssertionError("deleted-profile restore attempted monolithic database read")
            return original_read(z, name, *args, **kwargs)
        with patch.object(zipfile.ZipFile, "read", guarded_read):
            result = self.db.restore_deleted_profile(str(tombstone))
        self.assertTrue(result["ok"])
        self.assertEqual(result["profileId"], "p1")

    def test_health_report_detects_same_count_derived_index_tamper(self):
        self.db.import_legacy_backup(sample_backup())
        before_revision = self.db.get_profile_revision("p1")
        before_payload = canonical_json(self.db.load_profile_data("p1"))
        self.assertTrue(self.db.health_report()["ok"])
        with self.db.conn:
            self.db.conn.execute(
                "UPDATE normalized_entities SET event_date='2099-12-31' WHERE profile_id='p1' AND collection_path='transacoes' AND id='tx1a'"
            )
        self.assertEqual(self.db.conn.execute(
            "SELECT COUNT(*) FROM normalized_entities WHERE profile_id='p1' AND collection_path='transacoes'"
        ).fetchone()[0], 2)
        report = self.db.health_report()
        self.assertFalse(report["ok"])
        p1 = next(x for x in report["profiles"] if x["profileId"] == "p1")
        self.assertTrue(p1["derivedIndexTracked"])
        self.assertFalse(p1["derivedIndexOk"])
        self.assertEqual(self.db.get_profile_revision("p1"), before_revision)
        self.assertEqual(canonical_json(self.db.load_profile_data("p1")), before_payload)

    def test_backup_refuses_tracked_derived_index_tamper_and_preserves_existing_file(self):
        self.db.import_legacy_backup(sample_backup())
        destination = self.root / "derived-tamper-backup.borion"
        self.db.create_borion_backup(destination)
        previous = destination.read_bytes()
        with self.db.conn:
            self.db.conn.execute(
                "UPDATE transactions SET tx_date='2099-01-01' WHERE profile_id='p1' AND id='tx1a'"
            )
        with self.assertRaises(IntegrityError):
            self.db.create_borion_backup(destination)
        self.assertEqual(destination.read_bytes(), previous)
        self.assertFalse(destination.with_suffix(destination.suffix + ".tmp").exists())

    def test_borion_validator_rejects_same_count_index_tamper_under_policy2(self):
        self.db.import_legacy_backup(sample_backup())
        good = self.root / "policy2-good.borion"
        bad = self.root / "policy2-index-tamper.borion"
        self.db.create_borion_backup(good)
        self.assertEqual(validate_borion_archive(good)["integrityPolicyVersion"], 2)
        with tempfile.TemporaryDirectory(prefix="policy2_edit_") as td:
            root = Path(td)
            with zipfile.ZipFile(good, "r") as z:
                z.extractall(root)
            dbfile = root / "database" / "borion.sqlite"
            c = sqlite3.connect(dbfile)
            try:
                c.execute(
                    "UPDATE normalized_entities SET status='tampered-same-count' WHERE profile_id='p1' AND collection_path='transacoes' AND id='tx1a'"
                )
                c.commit()
            finally:
                c.close()
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            db_raw = dbfile.read_bytes()
            db_hash = sha256_bytes(db_raw)
            manifest["database"]["sha256"] = db_hash
            manifest["database"]["size"] = len(db_raw)
            manifest_raw = (canonical_json(manifest) + "\n").encode("utf-8")
            hashes = {"manifest.json": sha256_bytes(manifest_raw), "database/borion.sqlite": db_hash}
            with zipfile.ZipFile(bad, "w", compression=zipfile.ZIP_DEFLATED) as z:
                z.writestr("manifest.json", manifest_raw)
                z.write(dbfile, "database/borion.sqlite")
                z.writestr("integrity/hashes.json", canonical_json(hashes) + "\n")
        with self.assertRaises(IntegrityError):
            validate_borion_archive(bad)

    def test_same_count_index_tamper_does_not_rewrite_canonical_payload_on_boot(self):
        self.db.import_legacy_backup(sample_backup())
        before = canonical_json(self.db.load_profile_data("p1"))
        before_revision = self.db.get_profile_revision("p1")
        with self.db.conn:
            self.db.conn.execute(
                "UPDATE normalized_entities SET event_date='2099-12-31' WHERE profile_id='p1' AND collection_path='transacoes' AND id='tx1a'"
            )
        self.db.close()
        reopened = BorionDatabase(self.db_path)
        try:
            # Startup remains count-light for fast first render; diagnostics catch
            # the cryptographic drift without touching canonical authority.
            self.assertEqual(canonical_json(reopened.load_profile_data("p1")), before)
            self.assertEqual(reopened.get_profile_revision("p1"), before_revision)
            self.assertFalse(reopened.health_report()["ok"])
        finally:
            reopened.close()
        self.db = BorionDatabase(self.root / "replacement-after-index-tamper.sqlite")

    def test_save_config_preserves_authoritative_profile_order(self):
        self.db.import_legacy_backup(sample_backup())
        self.db.save_profiles([
            {"id":"p2","name":"Amanda","email":"","cloud":False,"createdAt":"2026-01-02"},
            {"id":"p1","name":"Pedro","email":"","cloud":False,"createdAt":"2026-01-01","customProfileField":"survive"},
        ])
        result = dispatch_desktop_command(self.db, "desktop_save_config", {
            "config": {"theme":"light","font":"compact","profileOrder":["p1","p2"]}
        })
        self.assertEqual(result["config"]["profileOrder"], ["p2","p1"])
        self.assertEqual(result["config"]["theme"], "light")
        snap = self.db.load_account_snapshot()
        self.assertEqual(snap["config"]["profileOrder"], ["p2","p1"])

    def test_manual_backup_ipc_uses_host_directory_not_webview_path(self):
        self.db.import_legacy_backup(sample_backup())
        host_dir = self.root / "native-owned-backups"
        evil_dir = self.root / "webview-chosen"
        result = dispatch_desktop_command(
            self.db, "desktop_create_backup",
            {"reason":"manual-ui", "path":str(evil_dir / "evil.borion")},
            manual_backup_dir=host_dir,
        )
        backup = Path(result["path"])
        self.assertTrue(result["ok"])
        self.assertTrue(backup.is_file())
        self.assertEqual(backup.parent.resolve(), host_dir.resolve())
        self.assertFalse(evil_dir.exists())
        self.assertEqual(validate_borion_archive(backup)["backupType"], "manual-ui")
        with self.assertRaises(ValidationError):
            dispatch_desktop_command(self.db, "desktop_create_backup", {"reason":"manual"})

    def test_startup_rejects_noncanonical_profile_metadata_even_if_valid_json(self):
        self.db.import_legacy_backup(sample_backup())
        raw = self.db.conn.execute("SELECT raw_json FROM profiles WHERE id='p1'").fetchone()[0]
        obj = json.loads(raw)
        noncanonical = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False)
        with self.db.conn:
            self.db.conn.execute("UPDATE profiles SET raw_json=? WHERE id='p1'", (noncanonical,))
        self.db.close()
        with self.assertRaises(IntegrityError):
            BorionDatabase(self.db_path)
        self.db = BorionDatabase(self.root / "replacement-after-profile-metadata.sqlite")

    def test_app_meta_is_strict_canonical_authority(self):
        self.db.import_legacy_backup(sample_backup())
        with self.db.conn:
            self.db.conn.execute("UPDATE app_meta SET value_json=? WHERE key='config'", ('{ "theme" : "dark" }',))
        with self.assertRaises(IntegrityError):
            self.db.load_account_snapshot()

    def test_startup_snapshot_cache_invalidates_after_same_connection_change(self):
        self.db.import_legacy_backup(sample_backup())
        self.db.close()
        self.db = BorionDatabase(self.db_path)
        raw = self.db.conn.execute("SELECT raw_json FROM profile_payloads WHERE profile_id='p1'").fetchone()[0]
        with self.db.conn:
            self.db.conn.execute("UPDATE profile_payloads SET raw_json=? WHERE profile_id='p1'", (raw + " ",))
        with self.assertRaises(IntegrityError):
            self.db.load_account_snapshot()

    def test_startup_snapshot_cache_invalidates_after_external_connection_change(self):
        self.db.import_legacy_backup(sample_backup())
        self.db.close()
        self.db = BorionDatabase(self.db_path)
        external = sqlite3.connect(self.db_path)
        try:
            raw = external.execute("SELECT raw_json FROM profile_payloads WHERE profile_id='p1'").fetchone()[0]
            external.execute("UPDATE profile_payloads SET raw_json=? WHERE profile_id='p1'", (raw + " ",))
            external.commit()
        finally:
            external.close()
        with self.assertRaises(IntegrityError):
            self.db.load_account_snapshot()

    def test_legacy_json_file_rejects_nonfinite_numbers(self):
        payload = sample_backup()
        payload["dataByProfile"]["p1"]["transacoes"][0]["valor"] = float("nan")
        path = self.root / "nonfinite-legacy.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=True), encoding="utf-8")
        with self.assertRaisesRegex(ValidationError, "non-finite"):
            load_legacy_backup_file(path)

    def test_query_transactions_rejects_noncanonical_derived_row(self):
        self.db.import_legacy_backup(sample_backup())
        raw = self.db.conn.execute("SELECT raw_json FROM transactions WHERE profile_id='p1' AND id='tx1a'").fetchone()[0]
        obj = json.loads(raw)
        with self.db.conn:
            self.db.conn.execute(
                "UPDATE transactions SET raw_json=? WHERE profile_id='p1' AND id='tx1a'",
                (json.dumps(obj, ensure_ascii=False, indent=2),),
            )
        with self.assertRaises(IntegrityError):
            self.db.query_transactions("p1")

    def test_compound_audit_reader_rejects_noncanonical_row(self):
        self.db.import_legacy_backup(sample_backup())
        rev = self.db.get_profile_revision("p1")
        self.db.apply_compound_operations("p1", [
            {"action":"update","path":"transacoes","entityId":"tx1a","patch":{"nome":"audit"}}
        ], expected_revision=rev)
        row = self.db.conn.execute("SELECT operation_id,raw_json FROM compound_operations WHERE profile_id='p1'").fetchone()
        obj = json.loads(row[1])
        with self.db.conn:
            self.db.conn.execute("UPDATE compound_operations SET raw_json=? WHERE operation_id=?", (json.dumps(obj, indent=2), row[0]))
        with self.assertRaises(IntegrityError):
            self.db.list_compound_operations("p1")

    def test_ipc_has_no_generic_sql_or_filesystem_escape_hatch(self):
        self.db.import_legacy_backup(sample_backup())
        for command in ("desktop_execute_sql", "desktop_read_file", "desktop_shell", "desktop_entity_create"):
            with self.assertRaises(ValidationError):
                dispatch_desktop_command(self.db, command, {"sql":"DROP TABLE profiles", "path":"/etc/passwd"})


if __name__ == "__main__": unittest.main(verbosity=2)
