#!/usr/bin/env python3
from __future__ import annotations
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from core.borion_core import BorionDatabase
from tests.test_core import sample_backup


def main():
    with tempfile.TemporaryDirectory(prefix="borion_native_host_") as td:
        root = Path(td); db_path = root / "borion.sqlite"
        db = BorionDatabase(db_path)
        try: db.import_legacy_backup(sample_backup())
        finally: db.close()
        manual = root / "manual"; deleted = root / "deleted"
        proc = subprocess.Popen([
            sys.executable, str(ROOT / "native-host" / "borion_host.py"),
            "--db", str(db_path), "--profile-delete-backups", str(deleted),
            "--manual-backups", str(manual), "--max-request-bytes", "65536",
        ], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=False)
        assert proc.stdin and proc.stdout
        seq = 0
        def send(command, payload=None):
            nonlocal seq
            seq += 1
            raw = json.dumps({"id": seq, "command": command, "payload": payload or {}}, separators=(",", ":"), ensure_ascii=False).encode() + b"\n"
            proc.stdin.write(raw); proc.stdin.flush()
            return json.loads(proc.stdout.readline().decode())
        try:
            boot = send("desktop_load_account")
            assert boot["ok"] and [p["id"] for p in boot["result"]["profiles"]] == ["p1", "p2"]
            rev = boot["result"]["__desktopMeta"]["profileRevisions"]["p1"]
            created = send("desktop_transaction_create", {
                "profileId": "p1", "item": {"id":"host-tx","tipo":"variavel","nome":"Host","data":"2026-08-28","valor":12.34},
                "expectedRevision": rev,
            })
            assert created["ok"] and created["result"]["revision"] == rev + 1
            stale = send("desktop_transaction_delete", {"profileId":"p1","entityId":"host-tx","expectedRevision":rev})
            assert not stale["ok"] and stale["error"]["type"] == "ConflictError"

            # Python's normal json.loads accepts NaN; the host must not. Malformed
            # JSON must not reuse the previous request id either.
            proc.stdin.write(b'{"id":900,"command":"desktop_save_config","payload":{"config":{"x":NaN}}}\n'); proc.stdin.flush()
            bad_json = json.loads(proc.stdout.readline().decode())
            assert not bad_json["ok"] and bad_json["error"]["type"] == "ValidationError" and bad_json["id"] is None

            # Duplicate keys are parser-ambiguous across runtimes and therefore
            # fail closed before a command can be selected.
            proc.stdin.write(b'{"id":902,"command":"desktop_health_check","command":"desktop_shell_exec","payload":{}}\n'); proc.stdin.flush()
            duplicate = json.loads(proc.stdout.readline().decode())
            assert not duplicate["ok"] and duplicate["error"]["type"] == "ValidationError" and duplicate["id"] is None

            # Invalid UTF-8 is normalized to the public ValidationError contract.
            proc.stdin.write(b'{"id":903,"command":"desktop_health_check","payload":{"x":"\xff"}}\n'); proc.stdin.flush()
            bad_utf8 = json.loads(proc.stdout.readline().decode())
            assert not bad_utf8["ok"] and bad_utf8["error"]["type"] == "ValidationError" and bad_utf8["id"] is None

            # Framing/types are strict: id must be scalar-safe, payload an object,
            # and unsupported top-level fields are rejected.
            for raw in (
                b'{"id":{},"command":"desktop_health_check","payload":{}}\n',
                b'{"id":904,"command":"desktop_health_check","payload":[]}\n',
                b'{"id":905,"command":"desktop_health_check","payload":{},"extra":true}\n',
            ):
                proc.stdin.write(raw); proc.stdin.flush()
                response = json.loads(proc.stdout.readline().decode())
                assert not response["ok"] and response["error"]["type"] == "ValidationError"

            unknown = send("desktop_shell_exec", {"command":"rm -rf /"})
            assert not unknown["ok"] and unknown["error"]["type"] == "ValidationError"

            backup = send("desktop_create_backup", {"reason":"host-test","path":"/tmp/evil-controlled-by-webview.borion"})
            assert backup["ok"]
            backup_path = Path(backup["result"]["path"]).resolve()
            assert backup_path.parent == manual.resolve()
            assert backup_path.exists() and backup_path.suffix == ".borion"

            # Oversized message must be drained fully; the next valid request must survive.
            giant = b'{"id":901,"command":"desktop_health_check","payload":{"padding":"' + (b"x" * 70000) + b'"}}\n'
            proc.stdin.write(giant); proc.stdin.flush()
            giant_response = json.loads(proc.stdout.readline().decode())
            assert not giant_response["ok"] and giant_response["error"]["type"] == "ValidationError"
            health = send("desktop_health_check")
            assert health["ok"] and health["result"]["ok"] is True
        finally:
            proc.stdin.close()
            rc = proc.wait(timeout=10)
            stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()
            if rc != 0:
                raise AssertionError(f"host exited {rc}: {stderr}")

        # Line framing is mandatory. A syntactically valid JSON request received
        # only at EOF without its terminating newline is rejected, not executed.
        no_newline = subprocess.run([
            sys.executable, str(ROOT / "native-host" / "borion_host.py"),
            "--db", str(db_path), "--profile-delete-backups", str(deleted),
            "--manual-backups", str(manual), "--max-request-bytes", "65536",
        ], input=b'{"id":999,"command":"desktop_health_check","payload":{}}',
           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
        assert no_newline.returncode == 0, no_newline.stderr.decode("utf-8", "replace")
        framed = json.loads(no_newline.stdout.decode().strip())
        assert not framed["ok"] and framed["id"] is None and framed["error"]["type"] == "ValidationError"

        reopened = BorionDatabase(db_path)
        try:
            assert reopened.health_report()["ok"] is True
            assert any(x.get("id") == "host-tx" for x in reopened.load_profile_data("p1")["transacoes"])
        finally:
            reopened.close()
    print("OK — isolated native-host proof: process IPC, typed CAS, duplicate-key/UTF-8/type/framing strictness, stale-id isolation, unknown-command fail-closed, host-owned backup path, bounded request recovery, durable SQLite reopen.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
