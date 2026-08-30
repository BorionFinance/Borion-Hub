# Borion 7.12.6 → SQLite — migration map (prototype schema v3)

Source inventory comes from `emptyData()` and `BORION_SYNCABLE_COLLECTIONS` in the supplied Borion 7.12.6 source.

## Account scope

| Legacy field | Desktop prototype destination | Strategy |
|---|---|---|
| `profiles[]` | `profiles` | normalized metadata + original JSON preserved |
| `config` | `app_meta.config` | canonical JSON |
| `__syncMeta640` | `app_meta.sync_meta` | retained for 7.12.6 compatibility; Desktop schema version is independent |
| wrapper metadata | `app_meta.legacy_wrapper` | preserved, never used as Desktop authority |

## Lossless profile authority during migration

Every profile is stored in `profile_payloads(raw_json, sha256)` before/alongside indexing. Unknown fields and future/old legacy fields survive round-trip. The prototype rejects a payload checksum mismatch when reading its own SQLite copy.

## Hot specialized tables

These are the first query-optimized projections:

| Legacy collection | SQLite table | Main indexed fields |
|---|---|---|
| `transacoes` | `transactions` | profile, date, kind, account |
| `contas` | `accounts` | profile/id |
| `cartoes` | `cards` | profile/id |
| `fixas` | `fixed_expenses` | profile/id |
| `agenda` | `agenda` | profile, due date, paid |
| `notes.items` | `notes` | profile, updated time |
| `reservas.boxes` | `reserve_boxes` | profile/id |
| `reservas.moves` | `reserve_moves` | profile, box, date |
| `tags` | `tags` | profile/id |

Indexed BRL money in specialized tables is stored as integer cents.

## Complete 7.12.6 synchronization inventory

Schema v3 retains `normalized_entities`, an audit/query index that covers **all 29 collections** from `BORION_SYNCABLE_COLLECTIONS` without changing the source payload:

1. `transacoes`
2. `tags`
3. `refunds`
4. `fixas`
5. `fixaPagamentos`
6. `estornos`
7. `liquidez`
8. `bens`
9. `contas`
10. `cartoes`
11. `boletos`
12. `transferencias`
13. `agenda`
14. `metas`
15. `notificacoes`
16. `assinaturas`
17. `assinaturaCobrancas`
18. `importBatches`
19. `accountMigrationReview`
20. `investimentos.emCaixa`
21. `investimentos.ativos`
22. `moedasEstrangeiras.positions`
23. `moedasEstrangeiras.moves`
24. `moedasEstrangeiras.rateHistory`
25. `reservas.boxes`
26. `reservas.moves`
27. `reservas.monthlyReports`
28. `cheques.items`
29. `notes.items`

Each generic entity index stores profile, collection path, stable/import id, useful date/relation/status/value projections, canonical `raw_json`, and SHA-256 of that entity. This is deliberately a compatibility-stage index: it gives complete audit visibility now while avoiding invented rigid schemas for legacy modules whose historical variants still need field-by-field study.

## Non-entity/profile configuration retained losslessly

`categorias`, `categoryColors`, `investirPlanejado`, `chartsStudio`, `patrimonioHistorico`, `modules`, `dashboard`, `importPreferences`, `migrationBackups`, `uiPreferences` and unknown keys remain in the canonical profile payload.

## Invariants enforced by tests

For every imported profile and every one of the 29 sync collections, the prototype records/compares:

- collection count;
- canonical collection SHA-256;
- entity-ID SHA-256;
- financial scalar fingerprint SHA-256 for known money fields;
- raw entity SHA-256 in `normalized_entities`.

For an unedited imported 7.12.6 snapshot, canonical `profiles`, `dataByProfile`, `config` and `__syncMeta640` round-trip unchanged. After Desktop-side edits, legacy `integrity.sha256`, `profileIds`, `dataProfileIds` and, when present, finalized snapshot checksums are recalculated instead of exporting stale values.

## IPC-aligned core operations now implemented

- `load_account_snapshot()` → shape expected by `desktop_load_account`;
- `save_profile_data()` → one transaction updates canonical payload + all projections;
- `save_profiles()` → upserts metadata but **never deletes omitted profiles**;
- generic create/update/delete is available for every syncable collection; deletes create `entity_tombstones`;
- explicit wrappers exist for the critical UI modules;
- `create_profile()` creates a complete empty 29-collection payload;
- `delete_profile()` requires a validated pre-delete `.borion` and writes `profile_tombstones`;
- schema version guard refuses databases created by a newer core.

Schema v3 adds `entity_tombstones` and `profile_tombstones` as audit/recovery metadata. Profile deletion is never inferred from omission in a UI list.
