# Borion Native Rust Contract Skeleton

Generated from native-port contract v4. This is **not** the final Tauri host and is not claimed to have been compiled in environments without Rust/Cargo.

It freezes dependency-free primitives first: IPC surface constants, money rounding, WAL checksum, host path-collision normalization, strict UTF-8 JSON/canonicalization, SHA-256, reference audit/Data Guard primitives, shared CRUD mutation semantics, and the exact SQLite v6 DDL. `tools/verify_rust_skeleton.py` regenerates this directory byte-for-byte, proves DDL parity with the 30 SQLite objects in the contract, and runs `cargo test --offline` automatically whenever Cargo is available.
