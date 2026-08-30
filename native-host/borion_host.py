#!/usr/bin/env python3
from __future__ import annotations
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.borion_core import BorionDatabase, ValidationError, canonical_json, dispatch_desktop_command, strict_json_loads


def emit(message):
    sys.stdout.write(canonical_json(message) + "\n")
    sys.stdout.flush()


def drain_to_newline(stream):
    while True:
        chunk = stream.readline(64 * 1024)
        if not chunk or chunk.endswith(b"\n"):
            return


def serve(args) -> int:
    db = BorionDatabase(args.db)
    try:
        stream = sys.stdin.buffer
        while True:
            raw = stream.readline(args.max_request_bytes + 1)
            if not raw:
                break
            if len(raw) > args.max_request_bytes:
                if not raw.endswith(b"\n"):
                    drain_to_newline(stream)
                emit({"id": None, "ok": False, "error": {"type": "ValidationError", "message": "IPC request exceeds host size limit"}})
                continue
            if not raw.endswith(b"\n") and len(raw) == args.max_request_bytes + 1:
                drain_to_newline(stream)
                emit({"id": None, "ok": False, "error": {"type": "ValidationError", "message": "IPC request exceeds host size limit"}})
                continue
            if not raw.endswith(b"\n"):
                emit({"id": None, "ok": False, "error": {"type": "ValidationError", "message": "Desktop host IPC request must end with newline"}})
                break
            req = None
            request_id = None
            try:
                req = strict_json_loads(raw, label="Desktop host IPC request")
                if not isinstance(req, dict):
                    raise ValidationError("Desktop host IPC request must be an object")
                extra = set(req) - {"id", "command", "payload"}
                if extra:
                    raise ValidationError("Desktop host IPC request contains unsupported top-level field(s): " + ", ".join(sorted(extra)))
                if "id" not in req:
                    raise ValidationError("Desktop host IPC request requires id")
                request_id = req.get("id")
                if isinstance(request_id, bool) or not (
                    (isinstance(request_id, int) and 0 <= request_id <= 9_007_199_254_740_991)
                    or (isinstance(request_id, str) and 0 < len(request_id) <= 128)
                ):
                    raise ValidationError("Desktop host IPC id must be a non-negative JSON-safe integer or non-empty string <= 128 chars")
                command = req.get("command")
                if not isinstance(command, str) or not command or len(command) > 128:
                    raise ValidationError("Desktop host IPC request requires command as a non-empty string <= 128 chars")
                payload = req.get("payload", {})
                if payload is None:
                    payload = {}
                if not isinstance(payload, dict):
                    raise ValidationError("Desktop host IPC payload must be an object")
                result = dispatch_desktop_command(
                    db, command, payload,
                    profile_delete_backup_dir=args.profile_delete_backups,
                    manual_backup_dir=args.manual_backups,
                )
                emit({"id": request_id, "ok": True, "result": result})
            except Exception as exc:
                emit({"id": request_id, "ok": False, "error": {"type": type(exc).__name__, "message": str(exc)}})
    finally:
        db.close()
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="Borion Desktop isolated IPC proof host")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--profile-delete-backups", type=Path, required=True)
    p.add_argument("--manual-backups", type=Path, required=True)
    p.add_argument("--max-request-bytes", type=int, default=2 * 1024 * 1024)
    args = p.parse_args(argv)
    if args.max_request_bytes < 1024:
        raise SystemExit("max-request-bytes too small")
    args.profile_delete_backups.mkdir(parents=True, exist_ok=True)
    args.manual_backups.mkdir(parents=True, exist_ok=True)
    return serve(args)

if __name__ == "__main__":
    raise SystemExit(main())
