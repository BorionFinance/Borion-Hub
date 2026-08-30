# Legacy import pipeline — checkpoint V7 / schema v6

## Sources recognized by content

1. `borion-account-backup` through schema 5352;
2. raw/current snapshot with `profiles + dataByProfile`, sync schema through 6401, even without `type`;
3. `multicap-profile-backup` v2;
4. ZIP containing exactly one recognized Borion source;
5. RAR by signature/content when a usable extraction backend exists.

Future schema/version is blocked until an explicit migrator exists.

## Pipeline

```text
file/signature
→ archive safety
→ format detector
→ canonical in-memory normalization
→ pure preview
→ 29 collection inventories
→ duplicate-ID report
→ reference audit
→ exact money fingerprint
→ validated pre-import .borion
→ SQLite transaction
→ reindex/integrity/FK checks
→ export round-trip
→ full BEFORE == AFTER comparison
→ success
```

The comparator includes collection IDs/hashes, exact money fingerprint, complete canonical profile payload including unknown/non-list modules, `config`, `__syncMeta640` and non-derived root metadata. R$0.01 drift is detected.

## Duplicate legacy IDs

Duplicates are reported but not silently repaired. Canonical data remains lossless. Targeted CRUD/compound mutation by ambiguous duplicate ID is fail-closed.

## Destructive account replacement

Before replacement, create/validate a pre-import `.borion`. The replacement transaction starts a new **entity audit generation** by clearing old entity tombstones and compound-operation logs. `profile_tombstones` intentionally remain durable recovery evidence; recovery listing hides a tombstone if that profile exists again. Any import failure rolls back both data and audit-generation changes.

## ZIP/RAR safety

- never trust extension;
- path traversal/Zip Slip blocked;
- absolute/Windows-drive/NUL paths blocked;
- symlink blocked;
- duplicate/case-insensitive ambiguous names blocked;
- unexpected executables blocked;
- nested archives blocked;
- file-count/size/compression-ratio limits;
- multiple different Borion backups in one archive = ambiguous and blocked.

## RAR status

V9 proves **real RAR4 and RAR5 method-0/Store containers** end-to-end with `rarfile`, including CRC, traversal and duplicate-name rejection. When libarchive is present its RAR/RAR5 reader is also exercised. **Compressed RAR is still not release-approved**: validate real compressed RAR4/RAR5 fixtures, packaged Windows backend behavior and licensing/redistribution before calling the RAR block complete.
