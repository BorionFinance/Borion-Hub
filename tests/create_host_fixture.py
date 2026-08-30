#!/usr/bin/env python3
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from core.borion_core import BorionDatabase
from tests.test_core import sample_backup
path = Path(sys.argv[1])
db = BorionDatabase(path)
try:
    db.import_legacy_backup(sample_backup())
finally:
    db.close()
print(path)
