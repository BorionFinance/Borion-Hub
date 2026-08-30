# Crash, recovery and backup invariants — schema v6 / V10

## Canonical authority

`profile_payloads.raw_json` + SHA-256 is the lossless authority. JSON is strict/canonical; non-finite numbers are rejected. Index tables are derived and may be reconstructed only from a valid canonical payload.

## Startup

Block:

- malformed WAL magic/version/page size/alignment;
- WAL header checksum mismatch;
- WAL frame salt/checksum mismatch;
- future schema;
- canonical checksum or canonical-byte mismatch;
- profiles/payload-set inconsistency;
- failed SQLite quick/integrity check;
- any `foreign_key_check` violation.

Startup remains count-light for first render. Derived-index cryptographic fingerprints are checked in diagnostics/backup; count drift may be losslessly rebuilt from canonical authority without changing payload/revision.

## Derived-index fingerprint policy v2

Each profile stores a fingerprint linked to the canonical payload SHA. New `.borion` backups use `integrityPolicyVersion: 2` and validate fingerprints inside the snapshot. A same-count row alteration therefore cannot pass simply by keeping table counts unchanged.

## Transaction crash invariant

No financial operation may commit halfway. A real subprocess kill test (`os._exit(91)`) after payload replacement but before commit must reopen to the previous revision/payload with no partial audit record.

## Backup creation invariant

- destination may not collide with SQLite main/WAL/SHM;
- disk-space preflight occurs first;
- derived indexes must be intact (old untracked fingerprints may be rebuilt losslessly once);
- snapshot integrity/FK checked;
- `.borion.tmp` is validated before replacing any existing destination;
- managed rotation only removes verified managed backups selected by policy.

## `.borion` validation invariant

Validation streams `database/borion.sqlite` to a bounded temp file while hashing; it does not `read()` the whole database member into RAM. It checks required members, hashes, size, DB schema, integrity/FK, record counts, profile/payload set, canonical payload hashes/bytes and policy-v2 derived fingerprints.

## Restore invariant

For an existing DB:

1. fully validate incoming `.borion`;
2. disk-space preflight;
3. create + validate pre-restore `.borion`;
4. **stream the SQLite member again and re-hash it** so validate→restore archive replacement/tamper is detected;
5. stage/validate SQLite;
6. quarantine existing main/WAL/SHM;
7. install new main;
8. post-validate;
9. remove quarantine only after success;
10. on failure, restore previous main/sidecars.

## Profile delete/recovery invariant

Deletion checks expected revision before backup. A verified pre-delete `.borion` is mandatory. Deleted-profile recovery also streams/re-hashes the SQLite member and restores exact payload/revision; tombstone remains immutable audit evidence.

## Remaining native validation

Rust/Tauri must reproduce these invariants and then be tested on real Windows with process kill, power loss/suspend, disk full, update failure and restore failure. Python is the behavior oracle, not the final runtime.
