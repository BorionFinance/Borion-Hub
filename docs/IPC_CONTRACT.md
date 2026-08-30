# Borion Desktop — IPC Contract v5 (reference schema v6)

The contract is intentionally narrow. WebView never receives generic SQL, shell or unrestricted filesystem access.

## Frozen surface (native-port contract v4)

- **13 fixed commands**;
- **11 entity families / 33 create-update-delete commands**;
- all entity writes use purpose-specific business commands;
- WebView filesystem path authority: **false**.

The v4 envelope is closed and strictly typed: unknown top-level fields, non-object payloads, invalid identifiers, unsafe/non-integer revisions, duplicate JSON keys, invalid UTF-8/surrogates, non-finite numeric overflow, excessive depth and framing violations fail closed. Each newline frame resets request-ID state so malformed input cannot inherit an earlier ID.

Fixed commands:

`desktop_load_account`, `desktop_health_check`, `desktop_audit_references`, `desktop_save_profile`, `desktop_save_profiles`, `desktop_save_config`, `desktop_create_profile`, `desktop_delete_profile`, `desktop_list_deleted_profiles`, `desktop_restore_deleted_profile`, `desktop_apply_compound`, `desktop_list_compound_operations`, `desktop_create_backup`.

## Read/bootstrap

### `desktop_load_account`
Returns the bootstrap snapshot plus schema/revisions. The core answers only after migrations/startup integrity checks. V8 may reuse the already SHA-verified parsed startup payload **once**; the cache is invalidated by same-connection or external DB changes and then consumed.

### `desktop_health_check`
Read-only structural diagnostics including derived-index fingerprint integrity. Heavy fingerprinting is outside the first-render path.

### `desktop_audit_references`
Read-only reference issue report. Legacy issues are reported, not silently repaired.

### `desktop_list_compound_operations`
Bounded read-only audit metadata for native compound writes.

### `desktop_list_deleted_profiles`
Recovery metadata only; no canonical financial payload.

## Config and backup

### `desktop_save_config`
Persists UI preferences. `profileOrder` is intentionally preserved from the authoritative explicit profile flow, so a delayed theme/font write cannot roll profile order back.

### `desktop_create_backup`
WebView can request a backup/reason but **cannot supply the destination path**. The native host injects the managed backup directory. This prevents arbitrary filesystem writes from the WebView.

## Mutation rule: CAS is mandatory

Every profile-targeted data mutation must include `expectedRevision`. Stale revision is fail-closed and does not consume a revision.

This includes `desktop_save_profile`, all entity mutations, `desktop_apply_compound`, and `desktop_delete_profile`.

Profile creation is explicit/native-first. `desktop_save_profiles` only updates existing profile metadata; omission never means delete. It is the authority for `profileOrder`.

## Purpose-specific CRUD families

`transaction`, `account`, `card`, `fixed_expense`, `boleto`, `transfer`, `goal`, `subscription`, `reserve_box`, `reserve_move`, `check`.

Pattern: `desktop_<family>_create|update|delete` with `profileId` + `expectedRevision`.

Duplicate legacy entity IDs are preserved but targeted mutation is rejected as ambiguous.

## Compound bundle — `desktop_apply_compound`

Rules:

- only the 29 canonical collection paths;
- max 256 operations;
- create/update/delete only;
- full candidate validated before commit;
- no new broken active reference;
- Data Guard requires explicit new tombstones for suspicious drops;
- retarget + delete may happen atomically;
- canonical payload, revision, tombstones, reindex/fingerprint and append-only audit log commit together;
- before/after canonical SHA-256 recorded;
- any failure rolls everything back.

## Adapter/runtime parity

- one safe entity change → purpose-specific CRUD;
- several canonical collection changes only → bounded compound bundle;
- config/sync/unknown drift too → whole-profile atomic fallback;
- >256 / ambiguous / unsupported → fallback, never unsafe generic IPC;
- stale revision marks profile desynced;
- failed/no-op mock mutations do **not** fabricate revision increments;
- native SQLite snapshot hydrates global legacy UI state before profile gate rendering.

## Profile lifecycle

`desktop_create_profile` creates native payload first. `desktop_delete_profile` checks revision before creating a verified pre-delete `.borion`, then deletes + records immutable tombstone. `desktop_restore_deleted_profile` validates the referenced backup and restores exact canonical payload + stored revision. Tombstone remains audit evidence.
