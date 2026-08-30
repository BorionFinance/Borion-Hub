#!/usr/bin/env python3
from __future__ import annotations
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from core.borion_core import BorionDatabase
from tests.test_core import sample_backup


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="borion_ipc_fuzz_") as td:
        root = Path(td)
        db_path = root / "borion.sqlite"
        db = BorionDatabase(db_path)
        try:
            db.import_legacy_backup(sample_backup())
        finally:
            db.close()

        manual = root / "manual"
        deleted = root / "deleted"
        proc = subprocess.Popen([
            sys.executable, str(ROOT / "native-host" / "borion_host.py"),
            "--db", str(db_path),
            "--profile-delete-backups", str(deleted),
            "--manual-backups", str(manual),
            "--max-request-bytes", "65536",
        ], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin and proc.stdout and proc.stderr

        seq = 10_000
        invalid_count = 0
        recovery_count = 0

        def raw_request(raw: bytes):
            proc.stdin.write(raw)
            proc.stdin.flush()
            line = proc.stdout.readline()
            if not line:
                raise AssertionError("host closed stdout before responding")
            return json.loads(line.decode("utf-8"))

        def health():
            nonlocal seq, recovery_count
            seq += 1
            req = {"id": seq, "command": "desktop_health_check", "payload": {}}
            response = raw_request(json.dumps(req, separators=(",", ":")).encode() + b"\n")
            assert response["id"] == seq and response["ok"] is True and response["result"]["ok"] is True
            recovery_count += 1

        # Parser/framing/object/type corpus. Each item is line-framed so a bad
        # request must fail without shifting the boundary of the following one.
        corpus = [
            b"null\n",
            b"[]\n",
            b"1\n",
            b"{}\n",
            b'{"id":1}\n',
            b'{"id":1,"command":null,"payload":{}}\n',
            b'{"id":1,"command":1,"payload":{}}\n',
            b'{"id":true,"command":"desktop_health_check","payload":{}}\n',
            b'{"id":-1,"command":"desktop_health_check","payload":{}}\n',
            b'{"id":9007199254740992,"command":"desktop_health_check","payload":{}}\n',
            b'{"id":{},"command":"desktop_health_check","payload":{}}\n',
            b'{"id":[],"command":"desktop_health_check","payload":{}}\n',
            b'{"id":1.5,"command":"desktop_health_check","payload":{}}\n',
            b'{"id":1,"command":"desktop_health_check","payload":[]}\n',
            b'{"id":1,"command":"desktop_health_check","payload":1}\n',
            b'{"id":1,"command":"desktop_health_check","payload":{},"extra":1}\n',
            b'{"id":1,"command":"desktop_health_check","command":"desktop_shell_exec","payload":{}}\n',
            b'{"id":1,"command":"desktop_health_check","payload":{"x":NaN}}\n',
            b'{"id":1,"command":"desktop_health_check","payload":{"x":Infinity}}\n',
            b'{"id":1,"command":"desktop_health_check","payload":{"x":1e10000}}\n',
            b'{"id":"\\ud800","command":"desktop_health_check","payload":{}}\n',
            b'{"id":1,"command":"desktop_health_check","payload":{"x":"\xff"}}\n',
            b'{"id":1,"command":"desktop_shell_exec","payload":{}}\n',
            b'{"id":1,"command":"","payload":{}}\n',
            b'{"id":1,"command":"' + (b"x" * 129) + b'","payload":{}}\n',
            b'{"id":"","command":"desktop_health_check","payload":{}}\n',
            b'{"id":"' + (b"x" * 129) + b'","command":"desktop_health_check","payload":{}}\n',
            b'{"id":1,"command":"desktop_transaction_delete","payload":{"profileId":"p1","entityId":"tx1a","expectedRevision":"1"}}\n',
            b'{"id":1,"command":"desktop_transaction_delete","payload":{"profileId":"p1","entityId":"tx1a","expectedRevision":true}}\n',
            b'{"id":1,"command":"desktop_transaction_delete","payload":{"profileId":1,"entityId":"tx1a","expectedRevision":1}}\n',
            b'{"id":1,"command":"desktop_transaction_delete","payload":{"profileId":"p1","entityId":1,"expectedRevision":1}}\n',
            b'{"id":1,"command":"desktop_list_compound_operations","payload":{"profileId":"p1","limit":"10"}}\n',
        ]

        try:
            health()
            for index, raw in enumerate(corpus, 1):
                response = raw_request(raw)
                assert response["ok"] is False, (index, response)
                assert response["error"]["type"] == "ValidationError", (index, response)
                invalid_count += 1
                if index % 5 == 0:
                    health()

            # Oversized request must be fully drained before the next line.
            giant = b'{"id":70000,"command":"desktop_health_check","payload":{"padding":"' + (b"x" * 70000) + b'"}}\n'
            response = raw_request(giant)
            assert response["ok"] is False and response["error"]["type"] == "ValidationError"
            invalid_count += 1
            health()

            # Valid string request ids are part of the frozen host protocol too.
            response = raw_request(b'{"id":"req-string-1","command":"desktop_health_check","payload":{}}\n')
            assert response["id"] == "req-string-1" and response["ok"] is True
            recovery_count += 1
        finally:
            proc.stdin.close()
            rc = proc.wait(timeout=10)
            stderr = proc.stderr.read().decode("utf-8", "replace")
            proc.stdout.close(); proc.stderr.close()
            if rc != 0:
                raise AssertionError(f"host exited {rc}: {stderr}")

        reopened = BorionDatabase(db_path)
        try:
            report = reopened.health_report()
            assert report["ok"] is True
            assert reopened.get_profile_revision("p1") == 1
        finally:
            reopened.close()

    print(f"OK — IPC protocol fuzz: {invalid_count} invalid requests rejected, {recovery_count} valid recovery/string-id requests passed, stream stayed synchronized, DB revision unchanged.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
