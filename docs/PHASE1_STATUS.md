# Phase 1 / reference-core status — V50

O original Borion 7.12.6 permanece protegido e byte-idêntico.

- SQLite schema v6; 29/29 caminhos; strict canonical JSON; money ROUND_HALF_UP; revision CAS; Data Guard; tombstones; reference audit.
- `.borion` policy v2, WAL checks, fingerprints derivados e deleted-profile recovery.
- **135/135 core tests**.
- **64 gates** no checkpoint host em runs divididos.
- contrato v4: 13 fixos + 33 CRUD = 46.
- **46/46 source-prepared, 0 pending, 0 compiled/parity-passed, 0 custom ACL-granted**.
- V45–V56 adicionam delete barrier, per-tombstone restore receipts, deep recovery proof, mock/native parity e rollback concorrente/atômico.

Próxima fase é prova executável em Windows/MSVC + Cargo.lock. Somente depois ACL e release final.
