PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    cloud INTEGER NOT NULL DEFAULT 0,
    created_at TEXT,
    updated_at TEXT,
    raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_payloads (
    profile_id TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
    raw_json TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS transactions (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    tx_date TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    value_cents INTEGER NOT NULL DEFAULT 0,
    account_id TEXT,
    payment_method TEXT,
    raw_json TEXT NOT NULL,
    PRIMARY KEY(profile_id, id)
);
CREATE INDEX IF NOT EXISTS idx_transactions_profile_date ON transactions(profile_id, tx_date);
CREATE INDEX IF NOT EXISTS idx_transactions_profile_kind_date ON transactions(profile_id, kind, tx_date);
CREATE INDEX IF NOT EXISTS idx_transactions_profile_account_date ON transactions(profile_id, account_id, tx_date);

CREATE TABLE IF NOT EXISTS accounts (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    bank TEXT NOT NULL DEFAULT '',
    balance_cents INTEGER NOT NULL DEFAULT 0,
    raw_json TEXT NOT NULL,
    PRIMARY KEY(profile_id, id)
);

CREATE TABLE IF NOT EXISTS cards (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    bank TEXT NOT NULL DEFAULT '',
    limit_cents INTEGER NOT NULL DEFAULT 0,
    raw_json TEXT NOT NULL,
    PRIMARY KEY(profile_id, id)
);

CREATE TABLE IF NOT EXISTS fixed_expenses (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    value_cents INTEGER NOT NULL DEFAULT 0,
    raw_json TEXT NOT NULL,
    PRIMARY KEY(profile_id, id)
);

CREATE TABLE IF NOT EXISTS agenda (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    due_date TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    paid INTEGER NOT NULL DEFAULT 0,
    raw_json TEXT NOT NULL,
    PRIMARY KEY(profile_id, id)
);
CREATE INDEX IF NOT EXISTS idx_agenda_profile_due ON agenda(profile_id, due_date, paid);

CREATE TABLE IF NOT EXISTS notes (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL DEFAULT 0,
    raw_json TEXT NOT NULL,
    PRIMARY KEY(profile_id, id)
);
CREATE INDEX IF NOT EXISTS idx_notes_profile_updated ON notes(profile_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS reserve_boxes (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    balance_cents INTEGER NOT NULL DEFAULT 0,
    raw_json TEXT NOT NULL,
    PRIMARY KEY(profile_id, id)
);

CREATE TABLE IF NOT EXISTS reserve_moves (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    box_id TEXT,
    move_date TEXT NOT NULL DEFAULT '',
    value_cents INTEGER NOT NULL DEFAULT 0,
    raw_json TEXT NOT NULL,
    PRIMARY KEY(profile_id, id)
);
CREATE INDEX IF NOT EXISTS idx_reserve_moves_profile_box_date ON reserve_moves(profile_id, box_id, move_date);

CREATE TABLE IF NOT EXISTS tags (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0,
    raw_json TEXT NOT NULL,
    PRIMARY KEY(profile_id, id)
);

CREATE TABLE IF NOT EXISTS normalized_entities (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    collection_path TEXT NOT NULL,
    id TEXT NOT NULL,
    event_date TEXT NOT NULL DEFAULT '',
    related_id TEXT,
    status TEXT NOT NULL DEFAULT '',
    value_cents INTEGER,
    raw_json TEXT NOT NULL,
    raw_sha256 TEXT NOT NULL,
    PRIMARY KEY(profile_id, collection_path, id)
);
CREATE INDEX IF NOT EXISTS idx_entities_collection_date ON normalized_entities(profile_id, collection_path, event_date);
CREATE INDEX IF NOT EXISTS idx_entities_collection_related ON normalized_entities(profile_id, collection_path, related_id);

CREATE TABLE IF NOT EXISTS entity_tombstones (
    tombstone_id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL,
    collection_path TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    deleted_at INTEGER NOT NULL,
    raw_json TEXT NOT NULL,
    raw_sha256 TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entity_tombstones_lookup ON entity_tombstones(profile_id, collection_path, entity_id, deleted_at DESC);

CREATE TABLE IF NOT EXISTS reference_issues (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    issue_key TEXT NOT NULL,
    severity TEXT NOT NULL,
    kind TEXT NOT NULL,
    source_collection TEXT NOT NULL,
    source_id TEXT NOT NULL DEFAULT '',
    field_name TEXT NOT NULL DEFAULT '',
    ref_collection TEXT NOT NULL DEFAULT '',
    ref_id TEXT NOT NULL DEFAULT '',
    legacy_rule INTEGER NOT NULL DEFAULT 0,
    detected_at INTEGER NOT NULL,
    raw_json TEXT NOT NULL,
    PRIMARY KEY(profile_id, issue_key)
);
CREATE INDEX IF NOT EXISTS idx_reference_issues_profile_severity ON reference_issues(profile_id, severity, kind);

CREATE TABLE IF NOT EXISTS profile_tombstones (
    tombstone_id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL,
    deleted_at INTEGER NOT NULL,
    profile_raw_json TEXT NOT NULL,
    payload_raw_json TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    backup_path TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_profile_tombstones_profile ON profile_tombstones(profile_id, deleted_at DESC);

CREATE TABLE IF NOT EXISTS compound_operations (
    operation_id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    operation_count INTEGER NOT NULL,
    before_sha256 TEXT NOT NULL,
    after_sha256 TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    raw_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_compound_operations_profile_time ON compound_operations(profile_id, created_at DESC);
