#!/usr/bin/env python3
import json
import subprocess
import sys
import tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from core.borion_core import canonical_json
from tests.test_core import sample_backup

with tempfile.TemporaryDirectory(prefix="borion_migration_harness_test_") as td:
    root = Path(td); source = root / "real-like-current.json"; report_path = root / "report.json"
    source.write_text(canonical_json(sample_backup()) + "\n", encoding="utf-8")
    proc = subprocess.run([
        sys.executable, str(ROOT / "tools" / "migration_before_after.py"), str(source), "--report", str(report_path)
    ], cwd=str(ROOT), text=True, capture_output=True)
    if proc.returncode != 0:
        raise SystemExit(f"migration harness failed: {proc.stdout}\n{proc.stderr}")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["ok"] is True
    assert report["source"]["profileCount"] == 2
    assert report["sqliteImportExport"]["roundtripOk"] is True
    assert report["borionBackupRestore"]["roundtripOk"] is True
    assert report["borionBackupRestore"]["snapshotExactMatch"] is True
    encoded = report_path.read_text(encoding="utf-8")
    for secret in ("Pedro", "Amanda", "Salário", "Nubank", "4000.1", "123.45"):
        assert secret not in encoded, secret
    assert report["privacy"] == {
        "profileNamesIncluded": False, "rawFinancialValuesIncluded": False, "rawPayloadIncluded": False,
    }
print("OK — migration BEFORE==AFTER harness: import/export + .borion restore exact, privacy-safe aggregate report, no raw names/financial values.")
