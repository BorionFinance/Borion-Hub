# Real-data migration acceptance gate

The existing `tools/migration_before_after.py` is the authoritative privacy-safe runner. Supply a **real anonymized Borion backup** and run:

`python tools/migration_before_after.py <backup> --report release/windows/evidence/real-migration-before-after.json`

The report intentionally records hashes, counts and drift summaries rather than raw financial values or profile names. The gate is not complete until the same anonymized source is repeated against the final compiled Rust/Tauri runtime and authority hashes/counts/money fingerprints agree.
