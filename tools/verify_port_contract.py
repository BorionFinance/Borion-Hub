#!/usr/bin/env python3
from __future__ import annotations
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VECTOR = ROOT / "port-contract" / "core-v6-vectors.json"
GEN = ROOT / "tools" / "generate_port_contract.py"


def fail(message: str) -> int:
    print(f"FAIL — {message}", file=sys.stderr)
    return 2


def main():
    if not VECTOR.is_file():
        return fail("missing port contract vector")
    expected = json.loads(VECTOR.read_text(encoding="utf-8"))
    surface = expected.get("surface") or {}
    if expected.get("contractVersion") != 4 or expected.get("prototypeSchemaVersion") != 6:
        return fail("unexpected port contract version/schema")
    if surface.get("syncableCollectionCount") != 29 or len(surface.get("syncableCollectionPaths") or []) != 29:
        return fail("port contract must enumerate 29 collection paths")
    if surface.get("fixedCommandCount") != 13 or len(surface.get("fixedCommands") or []) != 13:
        return fail("port contract must freeze 13 fixed IPC commands")
    if surface.get("entityFamilyCount") != 11 or surface.get("entityCommandCount") != 33:
        return fail("port contract must freeze 11 entity families / 33 entity commands")
    if surface.get("webviewFilesystemPathAuthority") is not False:
        return fail("WebView filesystem authority must remain disabled")
    if not (expected.get("canonicalJson") or {}).get("rejectNonFiniteNumbers"):
        return fail("strict JSON non-finite rejection missing")
    if not (expected.get("canonicalJson") or {}).get("rejectDuplicateObjectKeys"):
        return fail("strict JSON duplicate-key rejection missing")
    if not (expected.get("canonicalJson") or {}).get("strictUtf8"):
        return fail("strict JSON UTF-8 scalar validation missing")
    strictness = expected.get("ipcStrictness") or {}
    strict_cases = strictness.get("cases") or []
    if strictness.get("caseCount") != 15 or len(strict_cases) != 15:
        return fail("IPC strictness contract must contain 15 invalid-input vectors")
    if any(x.get("errorType") != "ValidationError" for x in strict_cases):
        return fail("all IPC strictness vectors must fail as ValidationError")
    host_policy = strictness.get("hostProtocol") or {}
    if host_policy.get("newlineRequired") is not True or host_policy.get("duplicateObjectKeysRejected") is not True:
        return fail("host line-framing/duplicate-key policy missing")
    if host_policy.get("staleRequestIdReuseForbidden") is not True:
        return fail("host stale request-id reuse must be forbidden")
    if host_policy.get("invalidUnicodeSurrogatesRejected") is not True or host_policy.get("numericOverflowToNonFiniteRejected") is not True:
        return fail("host Unicode/numeric-overflow strictness missing")
    if host_policy.get("maximumValidatedNestingDepth") != 128:
        return fail("host JSON nesting-depth contract missing")
    if (expected.get("optimisticConcurrency") or {}).get("errorType") != "ConflictError":
        return fail("stale CAS must freeze ConflictError semantics")
    if (expected.get("dataGuard") or {}).get("errorType") != "IntegrityError":
        return fail("Data Guard fail-closed semantics missing")

    crud = expected.get("crudTranscript") or {}
    families = crud.get("families") or []
    if crud.get("familyCount") != 11 or crud.get("commandCount") != 33 or len(families) != 11:
        return fail("CRUD transcript must exercise 11 families / 33 commands")
    if any(x.get("staleDeleteErrorType") != "ConflictError" for x in families):
        return fail("every CRUD family must reject stale delete with ConflictError")
    if any(x.get("missingAtCurrentRevisionDeleted") is not False for x in families):
        return fail("current-revision missing delete must be a no-op")
    if any(x.get("revisionAfterMissingNoop") != x.get("revisionAfterDelete") for x in families):
        return fail("missing current-revision delete must not create a phantom revision")

    fixed = expected.get("fixedCommandTranscript") or {}
    commands = fixed.get("commands") or []
    if fixed.get("commandCount") != 13 or len(commands) != 13 or fixed.get("allFixedCommandsExercised") is not True:
        return fail("all 13 fixed commands must be exercised")
    if sorted(x.get("command") for x in commands) != sorted(surface.get("fixedCommands") or []):
        return fail("fixed command transcript differs from frozen surface")

    schema = expected.get("sqliteSchema") or {}
    if schema.get("objectCount") != 30 or schema.get("tableCount") != 18 or schema.get("indexCount") != 12:
        return fail("SQLite schema must freeze 18 tables + 12 indexes = 30 objects")
    if len(schema.get("objects") or []) != 30:
        return fail("SQLite schema object list incomplete")

    wal = expected.get("walChecksum") or {}
    if wal.get("vectorCount") != 5 or len(wal.get("vectors") or []) != 5:
        return fail("WAL checksum vectors incomplete")

    path_cases = (expected.get("pathSafety") or {}).get("cases") or []
    if len(path_cases) != 4 or any(x.get("allowed") != x.get("expectedAllowed") for x in path_cases):
        return fail("path-safety vectors do not match expected policy")

    original = VECTOR.read_bytes()
    # Verification never rewrites the committed oracle. Recompute twice into
    # disposable paths; byte identity proves deterministic output and catches
    # hidden time/UUID/random state in the contract generator itself.
    with tempfile.TemporaryDirectory(prefix="borion_contract_verify_") as td:
        regenerated = []
        for index in (1, 2):
            path = Path(td) / f"core-v6-vectors-{index}.json"
            subprocess.run([sys.executable, str(GEN), "--output", str(path)], cwd=str(ROOT), check=True, stdout=subprocess.DEVNULL)
            regenerated.append(path.read_bytes())
    if regenerated[0] != regenerated[1]:
        print("FAIL — port contract generator is not byte-deterministic across two independent runs", file=sys.stderr)
        return 1
    if regenerated[0] != original:
        print("FAIL — current core output drifted from committed port contract; regenerate only with an intentional reviewed contract version change", file=sys.stderr)
        return 1
    print("OK — Native/Rust port contract v4 deterministic: schema v6, 29 collections, 13 fixed IPC, 11 entity families/33 CRUDs executed, CAS/no-op semantics, 30 SQLite objects, WAL/path vectors, strict IPC/JSON, money, Data Guard, reference audit and compound semantics.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
