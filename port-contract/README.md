# Native/Rust port contract v4

`core-v6-vectors.json` is the deterministic executable oracle for the native port. `tools/verify_port_contract.py` regenerates it twice and requires byte identity.

V4 retains the v3 schema/command/CAS/financial/WAL/path vectors and adds 15 strict invalid-input vectors covering closed-envelope IPC, typed identifiers and limits, strict revisions, duplicate keys, invalid UTF-8/surrogates, non-finite overflow, depth limits and framing recovery.

Changing this file intentionally requires regenerating/reviewing the contract and keeping the Rust/native parity gate green.
