use std::collections::{BTreeMap, BTreeSet};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use borion_native_core_contract::{canonical_json, money_to_cents, number_f64, parse_json, parse_json_bytes, sha256_hex, wal_checksum, JsonValue, WalByteOrder, SCHEMA_VERSION, SYNCABLE_COLLECTION_PATHS};
use borion_native_core_contract::domain::{
    self, apply_entity_mutation, apply_path_mutation, array_at, build_reference_issues,
    collection_key, detect_suspicious_profile_drop, entity_path, newly_introduced_reference_issues,
    required_revision, required_string, suspicious_drop_covered_by_new_tombstones,
};
use rusqlite::{params, types::ValueRef, Connection, OpenFlags, OptionalExtension, TransactionBehavior};
use tauri::ipc::{InvokeBody, Request, Response};
use crate::backup;

const SCHEMA_SQL: &str = include_str!("../../native-rust/schema_v6.sql");
static ID_SEQUENCE: AtomicU64 = AtomicU64::new(1);

#[derive(Debug, Clone)]
pub struct AppState {
    pub db_path: PathBuf,
    pub backup_dir: PathBuf,
    pub profile_delete_backup_dir: PathBuf,
}

struct TempSqliteCleanup(PathBuf);
impl TempSqliteCleanup { fn new(path:PathBuf)->Self{Self(path)} }
impl Drop for TempSqliteCleanup {
    fn drop(&mut self){
        let _=std::fs::remove_file(&self.0);
        let _=std::fs::remove_file(PathBuf::from(format!("{}-wal",self.0.to_string_lossy())));
        let _=std::fs::remove_file(PathBuf::from(format!("{}-shm",self.0.to_string_lossy())));
    }
}

struct DeleteBackupCleanup { path:PathBuf, armed:bool }
impl DeleteBackupCleanup {
    fn new(path:PathBuf)->Self{Self{path,armed:true}}
    fn disarm(&mut self){self.armed=false;}
}
impl Drop for DeleteBackupCleanup { fn drop(&mut self){if self.armed{let _=std::fs::remove_file(&self.path);}} }

fn now_ms() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0)
}

fn generated_id(prefix: &str) -> String {
    format!("{prefix}_{:x}_{:x}", now_ms(), ID_SEQUENCE.fetch_add(1, Ordering::Relaxed))
}

fn validation(message: impl Into<String>) -> String { format!("ValidationError: {}", message.into()) }
fn conflict(message: impl Into<String>) -> String { format!("ConflictError: {}", message.into()) }
fn integrity(message: impl Into<String>) -> String { format!("IntegrityError: {}", message.into()) }
fn db_error(error: rusqlite::Error) -> String { integrity(format!("SQLite error: {error}")) }

fn parse_payload(request: Request) -> Result<JsonValue, String> {
    let InvokeBody::Raw(bytes) = request.body() else { return Err(validation("Borion native IPC requires a raw UTF-8 JSON object body")); };
    let value = parse_json_bytes(bytes).map_err(|e| validation(format!("Invalid strict JSON payload: {e:?}")))?;
    if value.as_object().is_none() { return Err(validation("IPC payload must be an object")); }
    Ok(value)
}

fn response(value: JsonValue) -> Result<Response, String> {
    Ok(Response::new(canonical_json(&value).into_bytes()))
}

fn read_u32_be(bytes:&[u8])->Result<u32,String>{
    let array:<[u8;4]>::try_from(bytes).map_err(|_|integrity("Invalid 32-bit WAL field"))?;
    Ok(u32::from_be_bytes(array))
}

fn validate_existing_wal(path:&Path)->Result<(),String>{
    let wal=PathBuf::from(format!("{}-wal",path.to_string_lossy()));
    if !wal.exists(){return Ok(());}
    let size=wal.metadata().map_err(|e|integrity(format!("Cannot inspect existing WAL: {e}")))?.len();
    if size==0{return Ok(());}
    if size<32{return Err(integrity(format!("Existing WAL is truncated ({size} bytes)")));}
    let mut file=std::fs::File::open(&wal).map_err(|e|integrity(format!("Cannot open existing WAL: {e}")))?;
    let mut header=[0u8;32];
    file.read_exact(&mut header).map_err(|_|integrity("Existing WAL header is truncated"))?;
    let magic=read_u32_be(&header[0..4])?;
    if magic!=0x377f0682&&magic!=0x377f0683{return Err(integrity("Existing WAL header is invalid; refusing to ignore possible committed data"));}
    let wal_version=read_u32_be(&header[4..8])?;
    if wal_version!=3_007_000{return Err(integrity(format!("Unsupported SQLite WAL format version: {wal_version}")));}
    let mut page_size=read_u32_be(&header[8..12])?;
    if page_size==1{page_size=65_536;}
    if page_size<512||page_size>65_536||!page_size.is_power_of_two(){return Err(integrity(format!("Existing WAL page size is invalid: {page_size}")));}
    let frame_size=24u64+u64::from(page_size);
    if (size-32)%frame_size!=0{return Err(integrity("Existing WAL has a truncated frame; refusing startup"));}
    let order=if magic==0x377f0682{WalByteOrder::Little}else{WalByteOrder::Big};
    let expected_header=wal_checksum(&header[..24],order,(0,0)).map_err(|_|integrity("Cannot checksum existing WAL header"))?;
    let stored_header=(read_u32_be(&header[24..28])?,read_u32_be(&header[28..32])?);
    if expected_header!=stored_header{return Err(integrity("Existing WAL header checksum is invalid"));}
    let salts=&header[16..24];
    let mut rolling=stored_header;
    let frame_count=(size-32)/frame_size;
    let mut frame_header=[0u8;24];
    let mut page=vec![0u8;page_size as usize];
    for index in 0..frame_count{
        file.read_exact(&mut frame_header).map_err(|_|integrity(format!("Existing WAL frame {} is truncated",index+1)))?;
        file.read_exact(&mut page).map_err(|_|integrity(format!("Existing WAL frame {} is truncated",index+1)))?;
        let page_number=read_u32_be(&frame_header[0..4])?;
        if page_number==0{return Err(integrity(format!("Existing WAL frame {} has invalid page number 0",index+1)));}
        if &frame_header[8..16]!=salts{return Err(integrity(format!("Existing WAL frame {} salt mismatch",index+1)));}
        let mut checksum_input=Vec::with_capacity(8+page.len());
        checksum_input.extend_from_slice(&frame_header[..8]);
        checksum_input.extend_from_slice(&page);
        let expected=wal_checksum(&checksum_input,order,rolling).map_err(|_|integrity("Cannot checksum existing WAL frame"))?;
        let stored=(read_u32_be(&frame_header[16..20])?,read_u32_be(&frame_header[20..24])?);
        if expected!=stored{return Err(integrity(format!("Existing WAL frame {} checksum mismatch",index+1)));}
        rolling=stored;
    }
    Ok(())
}

fn preflight_existing_database_readonly(path:&Path)->Result<(),String>{
    if !path.exists(){return Ok(());}
    // Existing financial state is inspected read-only before any migration,
    // journal-mode change or derived-index repair can write to it.
    let conn=Connection::open_with_flags(path,OpenFlags::SQLITE_OPEN_READ_ONLY).map_err(|e|integrity(format!("Cannot open existing database read-only before startup writes: {e}")))?;
    conn.execute_batch("PRAGMA query_only=ON; PRAGMA busy_timeout=5000;").map_err(db_error)?;
    let quick:String=conn.query_row("PRAGMA quick_check",[],|r|r.get(0)).map_err(db_error)?;
    if quick!="ok"{return Err(integrity(format!("SQLite quick_check failed before startup writes: {quick}")));}
    let current=schema_version_before_migration(&conn)?;
    if current>SCHEMA_VERSION as u64{return Err(validation(format!("Database schema {current} is newer than supported schema {SCHEMA_VERSION}")));}
    Ok(())
}

fn open_database(path: &Path) -> Result<Connection, String> {
    let conn=Connection::open(path).map_err(db_error)?;
    conn.execute_batch("PRAGMA foreign_keys=ON; PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA busy_timeout=5000; PRAGMA temp_store=MEMORY;").map_err(db_error)?;
    Ok(conn)
}

fn schema_version_before_migration(conn:&Connection)->Result<u64,String>{
    let exists:Option<i64>=conn.query_row("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'",[],|r|r.get(0)).optional().map_err(db_error)?;
    if exists.is_none(){return Ok(0);}
    let version:i64=conn.query_row("SELECT COALESCE(MAX(version),0) FROM schema_migrations",[],|r|r.get(0)).map_err(db_error)?;
    u64::try_from(version).map_err(|_|integrity("Negative database schema version"))
}

fn migrate_schema_transactional(conn:&mut Connection,fail_after_schema:bool)->Result<(),String>{
    let current=schema_version_before_migration(conn)?;
    if current>SCHEMA_VERSION as u64{return Err(validation(format!("Database schema {current} is newer than supported schema {SCHEMA_VERSION}")));}
    let tx=conn.transaction_with_behavior(TransactionBehavior::Immediate).map_err(db_error)?;
    tx.execute_batch(SCHEMA_SQL).map_err(db_error)?;
    if fail_after_schema{return Err(integrity("Injected schema-migration failure before commit"));}
    let mut stmt=tx.prepare("PRAGMA table_info(profile_payloads)").map_err(db_error)?;
    let rows=stmt.query_map([],|r|r.get::<_,String>(1)).map_err(db_error)?;
    let mut columns=BTreeSet::new();for row in rows{columns.insert(row.map_err(db_error)?);}drop(stmt);
    if !columns.contains("revision"){
        tx.execute("ALTER TABLE profile_payloads ADD COLUMN revision INTEGER NOT NULL DEFAULT 0",[]).map_err(db_error)?;
    }
    tx.execute("INSERT OR IGNORE INTO schema_migrations(version,applied_at) VALUES(?,?)",params![SCHEMA_VERSION as i64,now_ms() as i64]).map_err(db_error)?;
    tx.commit().map_err(db_error)?;
    Ok(())
}

fn migrate_schema(conn:&mut Connection)->Result<(),String>{migrate_schema_transactional(conn,false)}

fn actual_collection_counts(conn:&Connection,pid:&str)->Result<BTreeMap<String,u64>,String>{
    let mut stmt=conn.prepare("SELECT collection_path,COUNT(*) FROM normalized_entities WHERE profile_id=? GROUP BY collection_path").map_err(db_error)?;
    let rows=stmt.query_map([pid],|r|Ok((r.get::<_,String>(0)?,r.get::<_,i64>(1)?))).map_err(db_error)?;
    let mut out=BTreeMap::new();for row in rows{let(k,v)=row.map_err(db_error)?;out.insert(k,u64::try_from(v).map_err(|_|integrity("Negative derived row count"))?);}Ok(out)
}

fn verify_startup_state(conn:&Connection)->Result<Vec<String>,String>{
    let mut profile_stmt=conn.prepare("SELECT id,raw_json FROM profiles ORDER BY id").map_err(db_error)?;
    let profile_rows=profile_stmt.query_map([],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?))).map_err(db_error)?;
    let mut profiles=Vec::new();for row in profile_rows{profiles.push(row.map_err(db_error)?);}drop(profile_stmt);
    let mut payload_stmt=conn.prepare("SELECT profile_id FROM profile_payloads").map_err(db_error)?;
    let payload_rows=payload_stmt.query_map([],|r|r.get::<_,String>(0)).map_err(db_error)?;
    let mut payload_ids=BTreeSet::new();for row in payload_rows{payload_ids.insert(row.map_err(db_error)?);}drop(payload_stmt);
    let profile_ids: BTreeSet<String>=profiles.iter().map(|x|x.0.clone()).collect();
    if profile_ids!=payload_ids{return Err(integrity(format!("Profile/payload set mismatch: profiles={profile_ids:?} payloads={payload_ids:?}")));}

    let specialized:[(&str,&[&str]);9]=[
        ("transactions",&["transacoes"]),("accounts",&["contas"]),("cards",&["cartoes"]),("fixed_expenses",&["fixas"]),("agenda",&["agenda"]),
        ("notes",&["notes","items"]),("reserve_boxes",&["reservas","boxes"]),("reserve_moves",&["reservas","moves"]),("tags",&["tags"]),
    ];
    let mut repaired=Vec::new();
    for (pid,raw_profile) in profiles{
        let profile=parse_stored(&raw_profile,&format!("Profile metadata JSON for {pid}"))?;
        if profile.get("id").and_then(JsonValue::as_str)!=Some(pid.as_str()){return Err(integrity(format!("Profile metadata id mismatch: {pid}")));}
        let data=load_profile(conn,&pid)?;
        let mut expected_by=BTreeMap::new();
        let mut expected_total=0u64;
        for dotted in SYNCABLE_COLLECTION_PATHS{
            let parts:Vec<&str>=dotted.split('.').collect();let count=array_at(&data,&parts).map(|x|x.len()).unwrap_or(0) as u64;
            expected_by.insert((*dotted).to_owned(),count);expected_total+=count;
        }
        let actual_by=actual_collection_counts(conn,&pid)?;
        let actual_total:u64=actual_by.values().sum();
        let mut drift=expected_total!=actual_total||expected_by.iter().any(|(k,v)|actual_by.get(k).copied().unwrap_or(0)!=*v);
        for (table,path) in &specialized{
            let expected=array_at(&data,*path).map(|x|x.len()).unwrap_or(0) as i64;
            let sql=format!("SELECT COUNT(*) FROM {table} WHERE profile_id=?");
            let actual:i64=conn.query_row(&sql,[pid.as_str()],|r|r.get(0)).map_err(db_error)?;
            if expected!=actual{drift=true;}
        }
        if drift{reindex_profile_atomic(conn,&pid,&data)?;repaired.push(pid);}
    }
    if !repaired.is_empty(){
        meta_set(conn,"lastIndexRepair",&obj([
            ("at".to_owned(),n(now_ms())),
            ("profiles".to_owned(),JsonValue::Array(repaired.iter().map(|x|s(x.clone())).collect())),
            ("reason".to_owned(),s("startup_derived_index_drift")),
        ]))?;
    }
    Ok(repaired)
}

pub fn initialize_state(db_path: PathBuf, backup_dir: PathBuf, profile_delete_backup_dir: PathBuf) -> Result<AppState,String> {
    if let Some(parent)=db_path.parent(){std::fs::create_dir_all(parent).map_err(|e|integrity(format!("Cannot create app data directory: {e}")))?;}
    std::fs::create_dir_all(&backup_dir).map_err(|e|integrity(format!("Cannot create backup directory: {e}")))?;
    std::fs::create_dir_all(&profile_delete_backup_dir).map_err(|e|integrity(format!("Cannot create profile-delete backup directory: {e}")))?;
    validate_existing_wal(&db_path)?;
    preflight_existing_database_readonly(&db_path)?;
    let mut conn=open_database(&db_path)?;
    migrate_schema(&mut conn)?;
    {
        let tx=conn.transaction_with_behavior(TransactionBehavior::Immediate).map_err(db_error)?;
        let config_exists:Option<i64>=tx.query_row("SELECT 1 FROM app_meta WHERE key='config'",[],|r|r.get(0)).optional().map_err(db_error)?;
        if config_exists.is_none(){tx.execute("INSERT INTO app_meta(key,value_json) VALUES('config','{}')",[]).map_err(db_error)?;}
        let sync_exists:Option<i64>=tx.query_row("SELECT 1 FROM app_meta WHERE key='sync_meta'",[],|r|r.get(0)).optional().map_err(db_error)?;
        if sync_exists.is_none(){tx.execute("INSERT INTO app_meta(key,value_json) VALUES('sync_meta','{\"schemaVersion\":6401}')",[]).map_err(db_error)?;}
        tx.commit().map_err(db_error)?;
    }
    verify_startup_state(&conn)?;
    let quick:String=conn.query_row("PRAGMA quick_check",[],|r|r.get(0)).map_err(db_error)?;
    if quick!="ok"{return Err(integrity(format!("SQLite quick_check failed at startup: {quick}")));}
    let mut fk_stmt=conn.prepare("PRAGMA foreign_key_check").map_err(db_error)?;
    let mut fk_rows=fk_stmt.query([]).map_err(db_error)?;
    if let Some(row)=fk_rows.next().map_err(db_error)?{
        let table:String=row.get(0).map_err(db_error)?;let rowid:Option<i64>=row.get(1).map_err(db_error)?;
        return Err(integrity(format!("SQLite foreign_key_check failed at startup: table={table} rowid={rowid:?}")));
    }
    drop(fk_rows);drop(fk_stmt);drop(conn);
    Ok(AppState{db_path,backup_dir,profile_delete_backup_dir})
}

fn obj(entries: impl IntoIterator<Item=(String,JsonValue)>) -> JsonValue { JsonValue::Object(entries.into_iter().collect()) }
fn s(value: impl Into<String>) -> JsonValue { JsonValue::String(value.into()) }
fn n(value:u64)->JsonValue{JsonValue::Number(value.to_string())}
fn ni(value:i64)->JsonValue{JsonValue::Number(value.to_string())}

fn parse_stored(raw:&str,label:&str)->Result<JsonValue,String>{
    let value=parse_json(raw).map_err(|e|integrity(format!("{label} is invalid strict JSON: {e:?}")))?;
    if canonical_json(&value)!=raw{return Err(integrity(format!("{label} is not canonical JSON")));} Ok(value)
}

fn meta_get(conn:&Connection,key:&str,default:JsonValue)->Result<JsonValue,String>{
    let raw:Option<String>=conn.query_row("SELECT value_json FROM app_meta WHERE key=?",[key],|r|r.get(0)).optional().map_err(db_error)?;
    match raw{Some(raw)=>parse_stored(&raw,&format!("app_meta[{key}]")),None=>Ok(default)}
}

fn meta_set(conn:&Connection,key:&str,value:&JsonValue)->Result<(),String>{
    let raw=canonical_json(value);conn.execute("INSERT INTO app_meta(key,value_json) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",params![key,raw]).map_err(db_error)?;Ok(())
}

const DERIVED_INDEX_FINGERPRINT_VERSION: u64 = 1;
const DERIVED_INDEX_TABLE_ORDERS: &[(&str, &str)] = &[
    ("transactions", "id"),
    ("accounts", "id"),
    ("cards", "id"),
    ("fixed_expenses", "id"),
    ("agenda", "id"),
    ("notes", "id"),
    ("reserve_boxes", "id"),
    ("reserve_moves", "id"),
    ("tags", "id"),
    ("normalized_entities", "collection_path,id"),
    ("reference_issues", "issue_key"),
];

const MONEY_FIELD_NAMES: &[&str] = &[
    "valor", "value", "amount", "total", "saldo", "saldoInicial", "saldoAntes",
    "saldoDepois", "valorAtual", "limite", "limit", "brlAmount", "valorPago",
    "valorParcela", "valorTotal", "meta", "valorMeta", "valorAlvo", "custo",
    "preco", "price", "principal", "juros", "rendimento", "rentabilidadeValor",
];

fn derived_meta_key(profile_id: &str) -> String {
    format!("derived_index_fingerprint:{profile_id}")
}

fn sqlite_value_json(value: ValueRef<'_>) -> Result<JsonValue, String> {
    match value {
        ValueRef::Null => Ok(JsonValue::Null),
        ValueRef::Integer(v) => Ok(ni(v)),
        ValueRef::Real(v) => number_f64(v).map_err(|e| integrity(format!("Non-finite SQLite REAL in derived index: {e:?}"))),
        ValueRef::Text(v) => std::str::from_utf8(v)
            .map(|x| s(x.to_owned()))
            .map_err(|_| integrity("Invalid UTF-8 text in derived index")),
        ValueRef::Blob(_) => Err(integrity("Unexpected BLOB in derived index fingerprint")),
    }
}

fn derived_index_fingerprint(conn: &Connection, pid: &str) -> Result<String, String> {
    let mut payload = BTreeMap::new();
    for (table, order_by) in DERIVED_INDEX_TABLE_ORDERS {
        let pragma = format!("PRAGMA table_info({table})");
        let mut col_stmt = conn.prepare(&pragma).map_err(db_error)?;
        let col_rows = col_stmt.query_map([], |row| row.get::<_, String>(1)).map_err(db_error)?;
        let mut columns = Vec::new();
        for row in col_rows { columns.push(s(row.map_err(db_error)?)); }
        if columns.is_empty() { return Err(integrity(format!("Derived index table missing: {table}"))); }

        let query = format!("SELECT * FROM {table} WHERE profile_id=? ORDER BY {order_by}");
        let mut stmt = conn.prepare(&query).map_err(db_error)?;
        let column_count = stmt.column_count();
        let mut rows = stmt.query(params![pid]).map_err(db_error)?;
        let mut json_rows = Vec::new();
        while let Some(row) = rows.next().map_err(db_error)? {
            let mut values = Vec::with_capacity(column_count);
            for index in 0..column_count {
                values.push(sqlite_value_json(row.get_ref(index).map_err(db_error)?)?);
            }
            json_rows.push(JsonValue::Array(values));
        }
        payload.insert((*table).to_owned(), obj([
            ("columns".to_owned(), JsonValue::Array(columns)),
            ("rows".to_owned(), JsonValue::Array(json_rows)),
        ]));
    }
    Ok(sha256_hex(canonical_json(&JsonValue::Object(payload)).as_bytes()))
}

fn read_derived_meta(conn: &Connection, pid: &str) -> Result<Option<JsonValue>, String> {
    let key = derived_meta_key(pid);
    let raw: Option<String> = conn.query_row("SELECT value_json FROM app_meta WHERE key=?", [key.as_str()], |r| r.get(0)).optional().map_err(db_error)?;
    match raw {
        None => Ok(None),
        Some(raw) => {
            let value = parse_stored(&raw, &format!("Derived index fingerprint metadata {pid}"))?;
            if value.as_object().is_none() { return Err(integrity(format!("Derived index fingerprint metadata is invalid: {pid}"))); }
            Ok(Some(value))
        }
    }
}

fn record_derived_fingerprint(conn: &Connection, pid: &str) -> Result<JsonValue, String> {
    let payload_sha: String = conn.query_row("SELECT sha256 FROM profile_payloads WHERE profile_id=?", [pid], |r| r.get(0))
        .optional().map_err(db_error)?.ok_or_else(|| validation(format!("Unknown profile: {pid}")))?;
    let meta = obj([
        ("derivedSha256".to_owned(), s(derived_index_fingerprint(conn, pid)?)),
        ("payloadSha256".to_owned(), s(payload_sha)),
        ("recordedAt".to_owned(), n(now_ms())),
        ("version".to_owned(), n(DERIVED_INDEX_FINGERPRINT_VERSION)),
    ]);
    meta_set(conn, &derived_meta_key(pid), &meta)?;
    Ok(meta)
}

fn derived_index_integrity(conn: &Connection, repair_untracked: bool) -> Result<JsonValue, String> {
    let mut stmt = conn.prepare("SELECT id FROM profiles ORDER BY id").map_err(db_error)?;
    let rows = stmt.query_map([], |r| r.get::<_, String>(0)).map_err(db_error)?;
    let mut ids = Vec::new();
    for row in rows { ids.push(row.map_err(db_error)?); }
    drop(stmt);

    let mut items = Vec::new();
    let mut tracked_count = 0u64;
    let mut all_ok = true;
    for pid in ids {
        let payload_sha: String = conn.query_row("SELECT sha256 FROM profile_payloads WHERE profile_id=?", [pid.as_str()], |r| r.get(0)).map_err(db_error)?;
        let mut meta = read_derived_meta(conn, &pid)?;
        if meta.is_none() && repair_untracked {
            let data = load_profile(conn, &pid)?;
            reindex_profile_atomic(conn, &pid, &data)?;
            meta = read_derived_meta(conn, &pid)?;
        }
        let actual = derived_index_fingerprint(conn, &pid)?;
        let tracked = meta.is_some();
        if tracked { tracked_count += 1; }
        let version_ok = meta.as_ref().and_then(|m| m.get("version")).and_then(JsonValue::as_u64_exact) == Some(DERIVED_INDEX_FINGERPRINT_VERSION);
        let payload_link_ok = meta.as_ref().and_then(|m| m.get("payloadSha256")).and_then(JsonValue::as_str) == Some(payload_sha.as_str());
        let derived_ok = meta.as_ref().and_then(|m| m.get("derivedSha256")).and_then(JsonValue::as_str) == Some(actual.as_str());
        let ok = !tracked || (version_ok && payload_link_ok && derived_ok);
        all_ok &= ok;
        items.push(obj([
            ("actualDerivedSha256".to_owned(), s(actual)),
            ("derivedFingerprintOk".to_owned(), if tracked { JsonValue::Bool(derived_ok) } else { JsonValue::Null }),
            ("ok".to_owned(), JsonValue::Bool(ok)),
            ("payloadLinkOk".to_owned(), if tracked { JsonValue::Bool(payload_link_ok) } else { JsonValue::Null }),
            ("profileId".to_owned(), s(pid)),
            ("recordedDerivedSha256".to_owned(), s(meta.as_ref().and_then(|m| m.get("derivedSha256")).and_then(JsonValue::as_str).unwrap_or(""))),
            ("tracked".to_owned(), JsonValue::Bool(tracked)),
        ]));
    }
    Ok(obj([
        ("ok".to_owned(), JsonValue::Bool(all_ok)),
        ("profileCount".to_owned(), n(items.len() as u64)),
        ("profiles".to_owned(), JsonValue::Array(items)),
        ("trackedCount".to_owned(), n(tracked_count)),
    ]))
}

pub(crate) fn assert_derived_indexes_intact(conn: &Connection, repair_untracked: bool) -> Result<JsonValue, String> {
    let mut report = derived_index_integrity(conn, repair_untracked)?;
    if report.get("ok") != Some(&JsonValue::Bool(true)) {
        return Err(integrity("Derived SQLite index fingerprint mismatch"));
    }
    if repair_untracked {
        let tracked = report.get("trackedCount").and_then(JsonValue::as_u64_exact).unwrap_or(0);
        let total = report.get("profileCount").and_then(JsonValue::as_u64_exact).unwrap_or(0);
        if tracked != total {
            report = derived_index_integrity(conn, false)?;
            let tracked2 = report.get("trackedCount").and_then(JsonValue::as_u64_exact).unwrap_or(0);
            let total2 = report.get("profileCount").and_then(JsonValue::as_u64_exact).unwrap_or(0);
            if report.get("ok") != Some(&JsonValue::Bool(true)) || tracked2 != total2 {
                return Err(integrity("Derived SQLite indexes could not be fully fingerprinted"));
            }
        }
    }
    Ok(report)
}

fn decimal_plain_text(input: &str) -> Option<String> {
    let trimmed = input.trim();
    if trimmed.is_empty() { return None; }
    let (sign, body) = if let Some(rest) = trimmed.strip_prefix('-') {
        ("-", rest)
    } else if let Some(rest) = trimmed.strip_prefix('+') {
        ("", rest)
    } else {
        ("", trimmed)
    };
    let exp_pos = body.find('e').or_else(|| body.find('E'));
    let (mantissa, exponent) = if let Some(pos) = exp_pos {
        let exponent_raw = &body[pos + 1..];
        if exponent_raw.is_empty() || exponent_raw.contains('e') || exponent_raw.contains('E') { return None; }
        (&body[..pos], exponent_raw.parse::<i64>().ok()?)
    } else { (body, 0i64) };
    let mut parts = mantissa.split('.');
    let whole = parts.next().unwrap_or("");
    let frac = parts.next().unwrap_or("");
    if parts.next().is_some() || (whole.is_empty() && frac.is_empty()) { return None; }
    if !whole.bytes().all(|b| b.is_ascii_digit()) || !frac.bytes().all(|b| b.is_ascii_digit()) { return None; }
    let whole = if whole.is_empty() { "0" } else { whole };
    let digits = format!("{whole}{frac}");
    let decimal_pos = i64::try_from(whole.len()).ok()?.checked_add(exponent)?;
    if decimal_pos > 1_000_000 || decimal_pos < -1_000_000 { return None; }
    let mut rendered = String::new();
    rendered.push_str(sign);
    if decimal_pos <= 0 {
        rendered.push_str("0.");
        rendered.extend(std::iter::repeat_n('0', usize::try_from(-decimal_pos).ok()?));
        rendered.push_str(&digits);
    } else {
        let pos = usize::try_from(decimal_pos).ok()?;
        if pos >= digits.len() {
            rendered.push_str(&digits);
            rendered.extend(std::iter::repeat_n('0', pos - digits.len()));
        } else {
            rendered.push_str(&digits[..pos]);
            rendered.push('.');
            rendered.push_str(&digits[pos..]);
        }
    }
    Some(rendered)
}

fn money_fingerprint_pairs(value: &JsonValue, prefix: &str, out: &mut Vec<JsonValue>) {
    match value {
        JsonValue::Object(map) => {
            for (key, child) in map {
                let child_path = if prefix.is_empty() { key.clone() } else { format!("{prefix}.{key}") };
                if MONEY_FIELD_NAMES.contains(&key.as_str()) {
                    let scalar = match child { JsonValue::String(v) | JsonValue::Number(v) => Some(v.as_str()), _ => None };
                    if let Some(decimal) = scalar.and_then(decimal_plain_text) {
                        out.push(JsonValue::Array(vec![s(child_path.clone()), s(decimal)]));
                    }
                }
                money_fingerprint_pairs(child, &child_path, out);
            }
        }
        JsonValue::Array(values) => {
            for (index, child) in values.iter().enumerate() {
                money_fingerprint_pairs(child, &format!("{prefix}[{index}]"), out);
            }
        }
        _ => {}
    }
}

fn python_scalar_string(value: &JsonValue) -> Option<String> {
    match value {
        JsonValue::Null => Some("None".to_owned()),
        JsonValue::String(v) | JsonValue::Number(v) => Some(v.clone()),
        JsonValue::Bool(true) => Some("True".to_owned()),
        JsonValue::Bool(false) => Some("False".to_owned()),
        _ => None,
    }
}

/// Match Python's `str(value or "")` / chained `a or b` semantics for legacy
/// scalar display/index fields. False, 0, empty strings and null must not become
/// literal "false"/"0" strings or suppress a valid fallback field.
fn python_or_scalar_string(value: Option<&JsonValue>) -> Option<String> {
    let value=value?;
    if !json_truthy(Some(value)){return None;}
    python_scalar_string(value)
}

fn first_python_field(obj: &JsonValue, keys: &[&str]) -> Option<String> {
    keys.iter().find_map(|key| python_or_scalar_string(obj.get(key)))
}

fn json_truthy(value: Option<&JsonValue>) -> bool {
    match value {
        None | Some(JsonValue::Null) => false,
        Some(JsonValue::Bool(v)) => *v,
        Some(JsonValue::Number(v)) => v.parse::<f64>().map(|x| x != 0.0).unwrap_or(true),
        Some(JsonValue::String(v)) => !v.is_empty(),
        Some(JsonValue::Array(v)) => !v.is_empty(),
        Some(JsonValue::Object(v)) => !v.is_empty(),
    }
}

fn list_profiles(conn:&Connection)->Result<Vec<JsonValue>,String>{
    let mut stmt=conn.prepare("SELECT id,raw_json FROM profiles ORDER BY rowid").map_err(db_error)?;let rows=stmt.query_map([],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?))).map_err(db_error)?;let mut out=Vec::new();
    for row in rows {let (pid,raw)=row.map_err(db_error)?;let value=parse_stored(&raw,&format!("Profile metadata {pid}"))?;if value.get("id").and_then(JsonValue::as_str)!=Some(pid.as_str()){return Err(integrity(format!("Profile metadata id mismatch: {pid}")));}out.push(value);}Ok(out)
}

fn profile_revision(conn:&Connection,pid:&str)->Result<u64,String>{
    conn.query_row("SELECT revision FROM profile_payloads WHERE profile_id=?",[pid],|r|r.get::<_,i64>(0)).optional().map_err(db_error)?.map(|x|u64::try_from(x).map_err(|_|integrity("Negative profile revision"))).transpose()?.ok_or_else(||validation(format!("Unknown profile: {pid}")))
}

fn load_profile(conn:&Connection,pid:&str)->Result<JsonValue,String>{
    let row:Option<(String,String)>=conn.query_row("SELECT raw_json,sha256 FROM profile_payloads WHERE profile_id=?",[pid],|r|Ok((r.get(0)?,r.get(1)?))).optional().map_err(db_error)?;let Some((raw,expected))=row else{return Err(validation(format!("Unknown profile: {pid}")));};
    if sha256_hex(raw.as_bytes())!=expected{return Err(integrity("Profile payload checksum mismatch"));}let value=parse_stored(&raw,&format!("Profile payload {pid}"))?;if value.as_object().is_none(){return Err(integrity("Profile payload is not an object"));}Ok(value)
}

fn replace_profile_payload(conn:&Connection,pid:&str,data:&JsonValue,expected:u64)->Result<u64,String>{
    let current=profile_revision(conn,pid)?;if current!=expected{return Err(conflict(format!("Profile revision conflict: expected {expected}, current {current}")));}
    let next=current.checked_add(1).ok_or_else(||integrity("Profile revision overflow"))?;let raw=canonical_json(data);let digest=sha256_hex(raw.as_bytes());
    let changed=conn.execute("UPDATE profile_payloads SET raw_json=?,sha256=?,updated_at=?,revision=? WHERE profile_id=? AND revision=?",params![raw,digest,now_ms() as i64,next as i64,pid,current as i64]).map_err(db_error)?;
    if changed!=1{return Err(conflict("Profile revision changed during save"));}Ok(next)
}

fn restore_profile_payload_preserve_revision(conn:&Connection,pid:&str,data:&JsonValue,preserve_revision:u64)->Result<(),String>{
    let current=profile_revision(conn,pid)?;
    let raw=canonical_json(data);
    let digest=sha256_hex(raw.as_bytes());
    let changed=conn.execute(
        "UPDATE profile_payloads SET raw_json=?,sha256=?,updated_at=?,revision=? WHERE profile_id=? AND revision=?",
        params![raw,digest,now_ms() as i64,preserve_revision as i64,pid,current as i64]
    ).map_err(db_error)?;
    if changed!=1{return Err(conflict("Profile revision changed during recovery"));}
    Ok(())
}

fn expected_normalized_object_count(data:&JsonValue)->usize{
    let mut total=0usize;
    for dotted in SYNCABLE_COLLECTION_PATHS{
        let parts:Vec<&str>=dotted.split('.').collect();
        total+=array_at(data,&parts).unwrap_or(&[]).iter().filter(|x|x.as_object().is_some()).count();
    }
    total
}

fn scalar_text(value:Option<&JsonValue>)->Option<String>{
    match value?{JsonValue::String(v)=>Some(v.clone()),JsonValue::Number(v)=>Some(v.clone()),JsonValue::Bool(v)=>Some(if *v{"true"}else{"false"}.to_owned()),_=>None}
}
fn field(obj:&JsonValue,key:&str)->Option<String>{python_or_scalar_string(obj.get(key))}
fn first_field(obj:&JsonValue,keys:&[&str])->Option<String>{
    keys.iter().find_map(|k| python_or_scalar_string(obj.get(k)))
}
fn money_value(value: Option<&JsonValue>) -> Result<i64, String> {
    match value {
        None | Some(JsonValue::Null) => Ok(0),
        Some(JsonValue::String(v)) if v.is_empty() => Ok(0),
        Some(JsonValue::Bool(_)) => Err(validation("Invalid monetary value: boolean")),
        Some(JsonValue::String(v)) | Some(JsonValue::Number(v)) => money_to_cents(v).map_err(|_| validation(format!("Invalid monetary value: {v}"))),
        Some(_) => Err(validation("Invalid monetary value type")),
    }
}
fn first_money_field(obj:&JsonValue,keys:&[&str])->Result<Option<i64>,String>{
    for key in keys {
        match obj.get(key) {
            None | Some(JsonValue::Null) => continue,
            Some(JsonValue::String(v)) if v.is_empty() => continue,
            value => return money_value(value).map(Some),
        }
    }
    Ok(None)
}
fn safe_id(prefix:&str,obj:&JsonValue,index:usize)->String{
    let raw = match obj.get("id") {
        Some(JsonValue::String(v)) => v.trim().to_owned(),
        Some(JsonValue::Number(v)) if v.parse::<f64>().ok().is_some_and(|x| x != 0.0) => v.trim().to_owned(),
        Some(JsonValue::Bool(true)) => "True".to_owned(),
        _ => String::new(),
    };
    if raw.is_empty(){format!("legacy_{prefix}_{index}")}else{raw}
}

fn clear_profile_indexes(conn:&Connection,pid:&str)->Result<(),String>{
    for table in ["transactions","accounts","cards","fixed_expenses","agenda","notes","reserve_boxes","reserve_moves","tags","normalized_entities","reference_issues"]{
        let sql=format!("DELETE FROM {table} WHERE profile_id=?");conn.execute(&sql,[pid]).map_err(db_error)?;
    }Ok(())
}

fn reindex_profile(conn:&Connection,pid:&str,data:&JsonValue)->Result<usize,String>{
    clear_profile_indexes(conn,pid)?;

    for (i,x) in array_at(data,&["transacoes"]).unwrap_or(&[]).iter().enumerate(){
        if x.as_object().is_none(){continue;}
        let value_cents=money_value(x.get("valor"))?;
        conn.execute(
            "INSERT INTO transactions(profile_id,id,kind,name,tx_date,category,value_cents,account_id,payment_method,raw_json) VALUES(?,?,?,?,?,?,?,?,?,?)",
            params![pid,safe_id("tx",x,i),field(x,"tipo").unwrap_or_default(),first_field(x,&["nome","descricao"]).unwrap_or_default(),field(x,"data").unwrap_or_default(),field(x,"categoria").unwrap_or_default(),value_cents,scalar_text(x.get("accountId")),scalar_text(x.get("formaPagamento")),canonical_json(x)]
        ).map_err(db_error)?;
    }
    for (i,x) in array_at(data,&["contas"]).unwrap_or(&[]).iter().enumerate(){
        if x.as_object().is_none(){continue;}
        let balance=if x.get("saldo").is_some(){money_value(x.get("saldo"))?}else{money_value(x.get("valor"))?};
        conn.execute("INSERT INTO accounts(profile_id,id,name,bank,balance_cents,raw_json) VALUES(?,?,?,?,?,?)",
            params![pid,safe_id("account",x,i),first_field(x,&["nome","name"]).unwrap_or_default(),first_field(x,&["banco","bank"]).unwrap_or_default(),balance,canonical_json(x)]).map_err(db_error)?;
    }
    for (i,x) in array_at(data,&["cartoes"]).unwrap_or(&[]).iter().enumerate(){
        if x.as_object().is_none(){continue;}
        let limit=if x.get("limite").is_some(){money_value(x.get("limite"))?}else{money_value(x.get("limit"))?};
        conn.execute("INSERT INTO cards(profile_id,id,name,bank,limit_cents,raw_json) VALUES(?,?,?,?,?,?)",
            params![pid,safe_id("card",x,i),first_field(x,&["nome","name"]).unwrap_or_default(),first_field(x,&["banco","bank"]).unwrap_or_default(),limit,canonical_json(x)]).map_err(db_error)?;
    }
    for (i,x) in array_at(data,&["fixas"]).unwrap_or(&[]).iter().enumerate(){
        if x.as_object().is_none(){continue;}
        conn.execute("INSERT INTO fixed_expenses(profile_id,id,name,category,value_cents,raw_json) VALUES(?,?,?,?,?,?)",
            params![pid,safe_id("fixed",x,i),first_field(x,&["nome","descricao"]).unwrap_or_default(),field(x,"categoria").unwrap_or_default(),money_value(x.get("valor"))?,canonical_json(x)]).map_err(db_error)?;
    }
    for (i,x) in array_at(data,&["agenda"]).unwrap_or(&[]).iter().enumerate(){
        if x.as_object().is_none(){continue;}
        conn.execute("INSERT INTO agenda(profile_id,id,due_date,title,paid,raw_json) VALUES(?,?,?,?,?,?)",
            params![pid,safe_id("agenda",x,i),field(x,"data").unwrap_or_default(),field(x,"titulo").unwrap_or_default(),if json_truthy(x.get("pago")){1}else{0},canonical_json(x)]).map_err(db_error)?;
    }
    for (i,x) in array_at(data,&["notes","items"]).unwrap_or(&[]).iter().enumerate(){
        if x.as_object().is_none(){continue;}
        let updated=match x.get("updatedAt") {
            None|Some(JsonValue::Null)=>0,
            Some(JsonValue::Number(v))|Some(JsonValue::String(v))=>v.parse::<i64>().map_err(|_|validation("Invalid notes.updatedAt integer"))?,
            Some(JsonValue::Bool(v))=>if *v{1}else{0},
            Some(_)=>return Err(validation("Invalid notes.updatedAt integer")),
        };
        conn.execute("INSERT INTO notes(profile_id,id,title,updated_at,raw_json) VALUES(?,?,?,?,?)",
            params![pid,safe_id("note",x,i),field(x,"title").unwrap_or_default(),updated,canonical_json(x)]).map_err(db_error)?;
    }
    for (i,x) in array_at(data,&["reservas","boxes"]).unwrap_or(&[]).iter().enumerate(){
        if x.as_object().is_none(){continue;}
        let balance=if x.get("saldo").is_some(){money_value(x.get("saldo"))?}else{money_value(x.get("valor"))?};
        conn.execute("INSERT INTO reserve_boxes(profile_id,id,name,balance_cents,raw_json) VALUES(?,?,?,?,?)",
            params![pid,safe_id("reserve_box",x,i),first_field(x,&["nome","name"]).unwrap_or_default(),balance,canonical_json(x)]).map_err(db_error)?;
    }
    for (i,x) in array_at(data,&["reservas","moves"]).unwrap_or(&[]).iter().enumerate(){
        if x.as_object().is_none(){continue;}
        let value=if x.get("valor").is_some(){money_value(x.get("valor"))?}else{money_value(x.get("value"))?};
        conn.execute("INSERT INTO reserve_moves(profile_id,id,box_id,move_date,value_cents,raw_json) VALUES(?,?,?,?,?,?)",
            params![pid,safe_id("reserve_move",x,i),first_python_field(x,&["boxId","reservaId"]),first_python_field(x,&["data","date"]).unwrap_or_default(),value,canonical_json(x)]).map_err(db_error)?;
    }
    for (i,x) in array_at(data,&["tags"]).unwrap_or(&[]).iter().enumerate(){
        if x.as_object().is_none(){continue;}
        conn.execute("INSERT INTO tags(profile_id,id,name,archived,raw_json) VALUES(?,?,?,?,?)",
            params![pid,safe_id("tag",x,i),first_field(x,&["name","nome"]).unwrap_or_default(),if json_truthy(x.get("archived")){1}else{0},canonical_json(x)]).map_err(db_error)?;
    }

    let mut normalized=0usize;
    for dotted in SYNCABLE_COLLECTION_PATHS {
        let parts:Vec<&str>=dotted.split('.').collect();
        let mut used=BTreeSet::new();
        for (i,x) in array_at(data,&parts).unwrap_or(&[]).iter().enumerate(){
            if x.as_object().is_none(){continue;}
            let mut id=safe_id(&dotted.replace('.', "_"),x,i);
            if !used.insert(id.clone()){
                id=format!("{id}__legacy_dup_{i}");
                used.insert(id.clone());
            }
            let event=first_python_field(x,&["data","date","dueDate","vencimento","ym","month","competencia"]).unwrap_or_default();
            let related=first_python_field(x,&["transactionId","accountId","fixaId","assinaturaId","boxId","reservaId","positionId","cartaoId","boletoId","lembreteId"]);
            let status=first_python_field(x,&["status","situacao","state","tipo","type","mode"]).unwrap_or_default();
            let cents=first_money_field(x,&["valor","amount","value","total","saldo","valorAtual","saldoInicial","brlAmount","limite"])?;
            let raw=canonical_json(x);
            let digest=sha256_hex(raw.as_bytes());
            conn.execute("INSERT INTO normalized_entities(profile_id,collection_path,id,event_date,related_id,status,value_cents,raw_json,raw_sha256) VALUES(?,?,?,?,?,?,?,?,?)",
                params![pid,*dotted,id,event,related,status,cents,raw,digest]).map_err(db_error)?;
            normalized+=1;
        }
    }

    for issue in build_reference_issues(data).map_err(|e|integrity(format!("Reference audit failed: {e:?}")))? {
        let raw=canonical_json(&issue.to_json());
        let key_material=obj([
            ("field".to_owned(),s(&issue.field)),
            ("kind".to_owned(),s(&issue.kind)),
            ("refCollection".to_owned(),s(&issue.ref_collection)),
            ("refId".to_owned(),s(&issue.ref_id)),
            ("sourceCollection".to_owned(),s(&issue.source_collection)),
            ("sourceId".to_owned(),s(&issue.source_id)),
        ]);
        let key=sha256_hex(canonical_json(&key_material).as_bytes());
        conn.execute("INSERT INTO reference_issues(profile_id,issue_key,severity,kind,source_collection,source_id,field_name,ref_collection,ref_id,legacy_rule,detected_at,raw_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            params![pid,key,issue.severity,issue.kind,issue.source_collection,issue.source_id,issue.field,issue.ref_collection,issue.ref_id,if issue.legacy_rule{1}else{0},now_ms() as i64,raw]).map_err(db_error)?;
    }
    record_derived_fingerprint(conn,pid)?;
    Ok(normalized)
}

fn reindex_profile_atomic(conn:&Connection,pid:&str,data:&JsonValue)->Result<usize,String>{
    conn.execute_batch("BEGIN IMMEDIATE").map_err(db_error)?;
    match reindex_profile(conn,pid,data){
        Ok(count)=>{
            if let Err(error)=conn.execute_batch("COMMIT").map_err(db_error){let _=conn.execute_batch("ROLLBACK");return Err(error);} 
            Ok(count)
        }
        Err(error)=>{let _=conn.execute_batch("ROLLBACK");Err(error)}
    }
}

fn inventory_json(data:&JsonValue)->JsonValue{
    let mut out=BTreeMap::new();
    for dotted in SYNCABLE_COLLECTION_PATHS{
        let parts:Vec<&str>=dotted.split('.').collect();
        let items=array_at(data,&parts).unwrap_or(&[]);
        let item_array=JsonValue::Array(items.to_vec());
        let canonical=canonical_json(&item_array);
        let ids=JsonValue::Array(items.iter().filter_map(|x|{
            let value=x.get("id")?;
            if matches!(value,JsonValue::Null){None}else{python_scalar_string(value).map(s)}
        }).collect());
        let mut money=Vec::new();
        for (index,item) in items.iter().enumerate(){
            if item.as_object().is_none(){continue;}
            let mut local=Vec::new();
            money_fingerprint_pairs(item,"",&mut local);
            for pair in local {
                let Some(values)=pair.as_array() else {continue;};
                if values.len()!=2{continue;}
                let path=values[0].as_str().unwrap_or("");
                let value=values[1].clone();
                money.push(JsonValue::Array(vec![s(format!("{index}:{path}")),value]));
            }
        }
        let money_array=JsonValue::Array(money);
        out.insert((*dotted).to_owned(),obj([
            ("canonicalSha256".to_owned(),s(sha256_hex(canonical.as_bytes()))),
            ("count".to_owned(),n(items.len() as u64)),
            ("idsSha256".to_owned(),s(sha256_hex(canonical_json(&ids).as_bytes()))),
            ("moneyFieldCount".to_owned(),n(money_array.as_array().map(|x|x.len()).unwrap_or(0) as u64)),
            ("moneySha256".to_owned(),s(sha256_hex(canonical_json(&money_array).as_bytes()))),
        ]));
    }
    JsonValue::Object(out)
}

fn reference_report(data:&JsonValue)->Result<JsonValue,String>{domain::reference_report_json(data).map_err(|e|integrity(format!("Reference audit failed: {e:?}")))}

fn save_profile_impl(conn:&mut Connection,pid:&str,candidate:JsonValue,expected:u64)->Result<JsonValue,String>{
    if candidate.as_object().is_none(){return Err(validation("desktop_save_profile requires profile data object"));}
    let before=load_profile(conn,pid)?;
    let before_revision=profile_revision(conn,pid)?;
    let (drops,covered)=domain::validate_profile_transition(&before,&candidate).map_err(integrity)?;
    let expected_normalized=expected_normalized_object_count(&candidate);

    let tx=conn.transaction_with_behavior(TransactionBehavior::Immediate).map_err(db_error)?;
    let revision=replace_profile_payload(&tx,pid,&candidate,expected)?;
    let normalized=reindex_profile(&tx,pid,&candidate)?;
    if normalized!=expected_normalized{
        return Err(integrity(format!("Normalized entity count mismatch during profile save: expected {expected_normalized}, indexed {normalized}")));
    }
    tx.commit().map_err(db_error)?;

    let post_commit = (|| -> Result<(),String>{
        let check:String=conn.query_row("PRAGMA integrity_check",[],|r|r.get(0)).map_err(db_error)?;
        if check!="ok"{return Err(integrity("SQLite integrity_check failed after profile save"));}
        let derived=derived_index_integrity(conn,false)?;
        if derived.get("ok")!=Some(&JsonValue::Bool(true)){return Err(integrity("Derived SQLite index fingerprint mismatch after profile save"));}
        Ok(())
    })();
    if let Err(post_error)=post_commit{
        let candidate_raw=canonical_json(&candidate);let candidate_sha=sha256_hex(candidate_raw.as_bytes());
        let recovery=(|| -> Result<(),String>{
            let tx=conn.transaction_with_behavior(TransactionBehavior::Immediate).map_err(db_error)?;
            let current:Option<(i64,String,String)>=tx.query_row("SELECT revision,sha256,raw_json FROM profile_payloads WHERE profile_id=?",[pid],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional().map_err(db_error)?;
            let rollback_safe=current.as_ref().map(|(rev,sha,raw)|u64::try_from(*rev).ok()==Some(revision)&&sha==&candidate_sha&&raw==&candidate_raw).unwrap_or(false);
            if !rollback_safe{return Err(integrity("Rollback refused because the profile changed concurrently before the atomic recovery transaction"));}
            restore_profile_payload_preserve_revision(&tx,pid,&before,before_revision)?;
            reindex_profile(&tx,pid,&before)?;
            tx.commit().map_err(db_error)?;
            let check:String=conn.query_row("PRAGMA integrity_check",[],|r|r.get(0)).map_err(db_error)?;
            if check!="ok"{return Err(integrity("SQLite integrity_check failed after rollback recovery"));}
            Ok(())
        })();
        return match recovery{
            Ok(())=>Err(post_error),
            Err(recovery_error)=>Err(integrity(format!("Post-commit validation failed and rollback recovery also failed. Original={post_error}; Recovery={recovery_error}"))),
        };
    }

    Ok(obj([
        ("compoundGuard".to_owned(),obj([("newReferenceIssues".to_owned(),n(0)),("tombstoneCoveredReferenceIssues".to_owned(),n(covered as u64))])),
        ("dataGuard".to_owned(),obj([("suspiciousDropReasons".to_owned(),JsonValue::Array(drops.iter().map(|x|x.to_json()).collect())),("tombstoneCovered".to_owned(),JsonValue::Bool(!drops.is_empty()))])),
        ("inventory".to_owned(),inventory_json(&candidate)),
        ("normalizedEntities".to_owned(),n(normalized as u64)),
        ("profileId".to_owned(),s(pid)),
        ("referenceIntegrity".to_owned(),reference_report(&candidate)?),
        ("revision".to_owned(),n(revision)),
    ]))
}

fn command_load_account(conn:&Connection)->Result<JsonValue,String>{
    let profiles=list_profiles(conn)?;let mut data=BTreeMap::new();let mut revisions=BTreeMap::new();for profile in &profiles{let pid=profile.get("id").and_then(JsonValue::as_str).ok_or_else(||integrity("Profile without id"))?;data.insert(pid.to_owned(),load_profile(conn,pid)?);revisions.insert(pid.to_owned(),n(profile_revision(conn,pid)?));}
    Ok(obj([("__desktopMeta".to_owned(),obj([("profileRevisions".to_owned(),JsonValue::Object(revisions)),("schemaVersion".to_owned(),n(SCHEMA_VERSION as u64))])),("__syncMeta640".to_owned(),meta_get(conn,"sync_meta",obj([("schemaVersion".to_owned(),n(6401))]))?),("config".to_owned(),meta_get(conn,"config",obj([]))?),("dataByProfile".to_owned(),JsonValue::Object(data)),("profiles".to_owned(),JsonValue::Array(profiles))]))
}

fn command_health(conn:&Connection)->Result<JsonValue,String>{
    let integrity_check:String=conn.query_row("PRAGMA integrity_check",[],|r|r.get(0)).map_err(db_error)?;
    let mut fk_stmt=conn.prepare("PRAGMA foreign_key_check").map_err(db_error)?;
    let mut fk_rows=fk_stmt.query([]).map_err(db_error)?;
    let mut fk_count=0i64;
    while fk_rows.next().map_err(db_error)?.is_some(){fk_count+=1;}
    drop(fk_rows);drop(fk_stmt);
    let schema:i64=conn.query_row("SELECT COALESCE(MAX(version),0) FROM schema_migrations",[],|r|r.get(0)).map_err(db_error)?;
    let derived_report=derived_index_integrity(conn,false)?;
    let mut derived_by_profile=BTreeMap::new();
    if let Some(items)=derived_report.get("profiles").and_then(JsonValue::as_array){
        for item in items{
            if let Some(pid)=item.get("profileId").and_then(JsonValue::as_str){derived_by_profile.insert(pid.to_owned(),item.clone());}
        }
    }
    let profiles=list_profiles(conn)?;
    let mut health_profiles=Vec::new();
    let mut canonical_ok=true;
    for profile in &profiles{
        let pid=profile.get("id").and_then(JsonValue::as_str).ok_or_else(||integrity("Profile without id"))?;
        let row:(i64,String,String)=conn.query_row("SELECT revision,sha256,raw_json FROM profile_payloads WHERE profile_id=?",[pid],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).map_err(db_error)?;
        let hash_ok=sha256_hex(row.2.as_bytes())==row.1 && parse_stored(&row.2,"Profile payload").is_ok();
        canonical_ok&=hash_ok;
        let normalized:i64=conn.query_row("SELECT COUNT(*) FROM normalized_entities WHERE profile_id=?",[pid],|r|r.get(0)).map_err(db_error)?;
        let errors:i64=conn.query_row("SELECT COUNT(*) FROM reference_issues WHERE profile_id=? AND severity='error'",[pid],|r|r.get(0)).map_err(db_error)?;
        let warnings:i64=conn.query_row("SELECT COUNT(*) FROM reference_issues WHERE profile_id=? AND severity='warning'",[pid],|r|r.get(0)).map_err(db_error)?;
        let derived=derived_by_profile.get(pid);
        let tracked=derived.and_then(|x|x.get("tracked")).and_then(JsonValue::as_bool).unwrap_or(false);
        let derived_ok=derived.and_then(|x|x.get("ok")).and_then(JsonValue::as_bool).unwrap_or(true);
        health_profiles.push(obj([
            ("canonicalHashOk".to_owned(),JsonValue::Bool(hash_ok)),
            ("canonicalSha256".to_owned(),s(row.1)),
            ("derivedIndexOk".to_owned(),JsonValue::Bool(derived_ok)),
            ("derivedIndexTracked".to_owned(),JsonValue::Bool(tracked)),
            ("normalizedEntities".to_owned(),ni(normalized)),
            ("profileId".to_owned(),s(pid)),
            ("referenceIssues".to_owned(),obj([("error".to_owned(),ni(errors)),("warning".to_owned(),ni(warnings))])),
            ("revision".to_owned(),ni(row.0)),
        ]));
    }
    let compound:i64=conn.query_row("SELECT COUNT(*) FROM compound_operations",[],|r|r.get(0)).map_err(db_error)?;
    let et:i64=conn.query_row("SELECT COUNT(*) FROM entity_tombstones",[],|r|r.get(0)).map_err(db_error)?;
    let pt:i64=conn.query_row("SELECT COUNT(*) FROM profile_tombstones",[],|r|r.get(0)).map_err(db_error)?;
    let derived_ok=derived_report.get("ok")==Some(&JsonValue::Bool(true));
    let ok=integrity_check=="ok"&&fk_count==0&&canonical_ok&&derived_ok&&schema==SCHEMA_VERSION as i64;
    Ok(obj([
        ("compoundOperationCount".to_owned(),ni(compound)),
        ("derivedIndexIntegrity".to_owned(),obj([
            ("ok".to_owned(),JsonValue::Bool(derived_ok)),
            ("profileCount".to_owned(),derived_report.get("profileCount").cloned().unwrap_or_else(||n(0))),
            ("trackedCount".to_owned(),derived_report.get("trackedCount").cloned().unwrap_or_else(||n(0))),
        ])),
        ("entityTombstoneCount".to_owned(),ni(et)),
        ("expectedSchemaVersion".to_owned(),n(SCHEMA_VERSION as u64)),
        ("foreignKeyIssueCount".to_owned(),ni(fk_count)),
        ("integrityCheck".to_owned(),s(integrity_check)),
        ("ok".to_owned(),JsonValue::Bool(ok)),
        ("profileCount".to_owned(),n(profiles.len() as u64)),
        ("profileTombstoneCount".to_owned(),ni(pt)),
        ("profiles".to_owned(),JsonValue::Array(health_profiles)),
        ("schemaVersion".to_owned(),ni(schema)),
    ]))
}

fn command_audit(conn:&Connection,payload:&JsonValue)->Result<JsonValue,String>{
    if let Some(pid)=payload.get("profileId"){let pid=pid.as_str().filter(|x|!x.is_empty()&&x.len()<=256).ok_or_else(||validation("desktop_audit_references requires profileId as a non-empty string when provided"))?;let mut report=reference_report(&load_profile(conn,pid)?)?;let report_obj=report.as_object_mut().ok_or_else(||integrity("Reference audit report is not an object"))?;report_obj.insert("profileId".to_owned(),s(pid));return Ok(report);}
    let profiles=list_profiles(conn)?;let mut per=BTreeMap::new();let mut errors=0u64;let mut warnings=0u64;for profile in profiles{let pid=profile.get("id").and_then(JsonValue::as_str).ok_or_else(||integrity("Profile without id"))?;let report=reference_report(&load_profile(conn,pid)?)?;if let Some(c)=report.get("counts"){errors+=c.get("error").and_then(JsonValue::as_u64_exact).unwrap_or(0);warnings+=c.get("warning").and_then(JsonValue::as_u64_exact).unwrap_or(0);}per.insert(pid.to_owned(),report);}Ok(obj([("counts".to_owned(),obj([("error".to_owned(),n(errors)),("warning".to_owned(),n(warnings))])),("profiles".to_owned(),JsonValue::Object(per)),("valid".to_owned(),JsonValue::Bool(errors==0))]))
}

fn command_save_profiles(conn:&mut Connection,payload:&JsonValue)->Result<JsonValue,String>{
    let profiles=payload.get("profiles").and_then(JsonValue::as_array).ok_or_else(||validation("profiles must be an array"))?;let mut seen=BTreeSet::new();for p in profiles{let id=p.get("id").and_then(JsonValue::as_str).ok_or_else(||validation("Profile without id"))?;if !seen.insert(id.to_owned()){return Err(validation("Duplicate profile id"));}let exists:Option<i64>=conn.query_row("SELECT 1 FROM profiles WHERE id=?",[id],|r|r.get(0)).optional().map_err(db_error)?;if exists.is_none(){return Err(validation(format!("Unknown profile in save_profiles; create explicitly first: {id}")));}}
    let tx=conn.transaction_with_behavior(TransactionBehavior::Immediate).map_err(db_error)?;for p in profiles{let id=p.get("id").and_then(JsonValue::as_str).ok_or_else(||integrity("Validated profile id disappeared during save_profiles"))?;let raw=canonical_json(p);let name=field(p,"name").unwrap_or_default();let email=field(p,"email").unwrap_or_default();let cloud=if json_truthy(p.get("cloud")){1}else{0};tx.execute("UPDATE profiles SET name=?,email=?,cloud=?,created_at=?,updated_at=?,raw_json=? WHERE id=?",params![name,email,cloud,scalar_text(p.get("createdAt")),scalar_text(p.get("updatedAt")),raw,id]).map_err(db_error)?;}
    let mut config=meta_get(&tx,"config",obj([]))?;let map=config.as_object_mut().ok_or_else(||integrity("Stored config is not an object"))?;map.insert("profileOrder".to_owned(),JsonValue::Array(profiles.iter().filter_map(|p|p.get("id").and_then(JsonValue::as_str).map(s)).collect()));meta_set(&tx,"config",&config)?;let total:i64=tx.query_row("SELECT COUNT(*) FROM profiles",[],|r|r.get(0)).map_err(db_error)?;tx.commit().map_err(db_error)?;Ok(obj([("preservedDatabaseProfiles".to_owned(),ni(total)),("saved".to_owned(),n(profiles.len() as u64))]))
}

fn command_save_config(conn:&mut Connection,payload:&JsonValue)->Result<JsonValue,String>{
    let candidate=payload.get("config").cloned().ok_or_else(||validation("config must be an object"))?;
    let mut candidate=candidate;
    if candidate.as_object().is_none(){return Err(validation("config must be an object"));}
    let current=meta_get(conn,"config",obj([]))?;
    if current.as_object().is_none(){return Err(integrity("Stored config is not an object"));}
    // Match the Python oracle: profile order is authoritative metadata owned by
    // save_profiles(). A delayed preference save must never erase it. If an old
    // database has no array yet, reconstruct order from the durable profile rows.
    let order=match current.get("profileOrder").and_then(JsonValue::as_array){
        Some(values)=>JsonValue::Array(values.iter().map(|value|{
            match python_scalar_string(value){
                Some(text)=>s(text),
                None=>s(canonical_json(value)),
            }
        }).collect()),
        None=>JsonValue::Array(list_profiles(conn)?.iter().filter_map(|p|p.get("id").and_then(JsonValue::as_str).map(s)).collect()),
    };
    candidate.as_object_mut().ok_or_else(||integrity("Validated config object disappeared before save"))?.insert("profileOrder".to_owned(),order);
    let tx=conn.transaction_with_behavior(TransactionBehavior::Immediate).map_err(db_error)?;
    meta_set(&tx,"config",&candidate)?;
    tx.commit().map_err(db_error)?;
    Ok(obj([("config".to_owned(),candidate),("ok".to_owned(),JsonValue::Bool(true))]))
}

fn empty_profile_data()->JsonValue{let mut root=JsonValue::Object(BTreeMap::new());for dotted in SYNCABLE_COLLECTION_PATHS{let parts:Vec<&str>=dotted.split('.').collect();let _=domain::array_at_mut_create(&mut root,&parts);}root}

fn command_create_profile(conn:&mut Connection,payload:&JsonValue)->Result<JsonValue,String>{
    let mut profile=payload.get("profile").cloned().ok_or_else(||validation("desktop_create_profile requires profile"))?;let map=profile.as_object_mut().ok_or_else(||validation("Profile must be an object"))?;let id=python_or_scalar_string(map.get("id")).unwrap_or_else(||generated_id("profile"));map.insert("id".to_owned(),s(&id));let exists:Option<i64>=conn.query_row("SELECT 1 FROM profiles WHERE id=?",[id.as_str()],|r|r.get(0)).optional().map_err(db_error)?;if exists.is_some(){return Err(validation("Profile id already exists"));}let data=match payload.get("data"){None|Some(JsonValue::Null)=>empty_profile_data(),Some(value)=>value.clone()};if data.as_object().is_none(){return Err(validation("Profile data must be an object"));}let raw=canonical_json(&profile);let payload_raw=canonical_json(&data);let digest=sha256_hex(payload_raw.as_bytes());let tx=conn.transaction_with_behavior(TransactionBehavior::Immediate).map_err(db_error)?;tx.execute("INSERT INTO profiles(id,name,email,cloud,created_at,updated_at,raw_json) VALUES(?,?,?,?,?,?,?)",params![id,field(&profile,"name").unwrap_or_default(),field(&profile,"email").unwrap_or_default(),if json_truthy(profile.get("cloud")){1}else{0},scalar_text(profile.get("createdAt")),scalar_text(profile.get("updatedAt")),raw]).map_err(db_error)?;tx.execute("INSERT INTO profile_payloads(profile_id,raw_json,sha256,updated_at,revision) VALUES(?,?,?,?,1)",params![id,payload_raw,digest,now_ms() as i64]).map_err(db_error)?;reindex_profile(&tx,&id,&data)?;let mut config=meta_get(&tx,"config",obj([]))?;let map=config.as_object_mut().ok_or_else(||integrity("Stored config is not an object"))?;let mut order=map.get("profileOrder").and_then(JsonValue::as_array).unwrap_or(&[]).iter().filter_map(|x|x.as_str()).filter(|x| *x != id.as_str()).map(s).collect::<Vec<_>>();order.push(s(&id));map.insert("profileOrder".to_owned(),JsonValue::Array(order));meta_set(&tx,"config",&config)?;tx.commit().map_err(db_error)?;Ok(obj([("ok".to_owned(),JsonValue::Bool(true)),("profile".to_owned(),profile),("revision".to_owned(),n(1))]))
}

fn confined_profile_delete_backup(state:&AppState,path:&Path)->Result<PathBuf,String>{
    if path.extension().and_then(|x|x.to_str())!=Some("borion"){return Err(integrity("Profile-delete backup must use .borion extension"));}
    let root=std::fs::canonicalize(&state.profile_delete_backup_dir).map_err(|e|integrity(format!("Cannot canonicalize profile-delete backup directory: {e}")))?;
    let target=std::fs::canonicalize(path).map_err(|e|integrity(format!("Cannot canonicalize profile-delete backup path: {e}")))?;
    if target.parent()!=Some(root.as_path()){return Err(integrity("Profile-delete backup path escapes host-owned recovery directory"));}
    Ok(target)
}

fn deleted_profile_backup_binding_ok(state:&AppState,pid:&str,tomb_sha:&str,backup_raw:&str,tomb_profile_raw:&str)->bool{
    let result=(||->Result<(),String>{
        let backup_path=confined_profile_delete_backup(state,Path::new(backup_raw))?;
        let nonce=now_ms().wrapping_add(ID_SEQUENCE.fetch_add(1,Ordering::Relaxed));
        let snapshot=state.profile_delete_backup_dir.join(format!("list-verify-{nonce}.sqlite"));
        let cleanup=TempSqliteCleanup::new(snapshot.clone());
        let(_manifest,_size,_sha)=backup::extract_verified_database(&backup_path,&snapshot,nonce)?;
        let src=Connection::open_with_flags(&snapshot,OpenFlags::SQLITE_OPEN_READ_ONLY).map_err(db_error)?;
        let profile_raw:Option<String>=src.query_row("SELECT raw_json FROM profiles WHERE id=?",[pid],|r|r.get(0)).optional().map_err(db_error)?;
        let payload_row:Option<(String,String)>=src.query_row("SELECT raw_json,sha256 FROM profile_payloads WHERE profile_id=?",[pid],|r|Ok((r.get(0)?,r.get(1)?))).optional().map_err(db_error)?;
        drop(src);drop(cleanup);
        let profile_raw=profile_raw.ok_or_else(||integrity("Verified delete backup is missing profile metadata"))?;
        let(payload_raw,payload_sha)=payload_row.ok_or_else(||integrity("Verified delete backup is missing profile payload"))?;
        if profile_raw!=tomb_profile_raw||payload_sha!=tomb_sha||sha256_hex(payload_raw.as_bytes())!=tomb_sha{return Err(integrity("Verified delete backup does not match tombstone"));}
        let profile=parse_stored(&profile_raw,"Deleted profile verification metadata")?;let data=parse_stored(&payload_raw,"Deleted profile verification payload")?;
        if profile.get("id").and_then(JsonValue::as_str)!=Some(pid)||data.as_object().is_none(){return Err(integrity("Verified delete backup profile binding is inconsistent"));}
        Ok(())
    })();result.is_ok()
}

fn command_list_deleted_profiles(state:&AppState,conn:&Connection,payload:&JsonValue)->Result<JsonValue,String>{
    let limit=match payload.get("limit"){None|Some(JsonValue::Null)=>100,Some(v)=>v.as_u64_exact().filter(|x|*x>=1&&*x<=500).ok_or_else(||validation("desktop_list_deleted_profiles requires limit as an integer from 1 to 500"))? as i64};
    let verify_pid=match payload.get("verifyProfileId"){None|Some(JsonValue::Null)=>None,Some(v)=>Some(v.as_str().filter(|x|!x.is_empty()&&x.len()<=256).ok_or_else(||validation("desktop_list_deleted_profiles requires verifyProfileId as a non-empty string when provided"))?.to_owned())};
    let mut stmt=conn.prepare("SELECT pt.tombstone_id,pt.profile_id,pt.deleted_at,pt.profile_raw_json,pt.backup_path,pt.reason,pt.payload_sha256 FROM profile_tombstones pt WHERE NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=pt.profile_id) ORDER BY pt.deleted_at DESC,pt.tombstone_id DESC LIMIT ?").map_err(db_error)?;
    let rows=stmt.query_map([limit],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get::<_,i64>(2)?,r.get::<_,String>(3)?,r.get::<_,String>(4)?,r.get::<_,String>(5)?,r.get::<_,String>(6)?))).map_err(db_error)?;
    let mut items=Vec::new();
    for row in rows{
        let(tid,pid,deleted,profile_raw,backup,reason,sha)=row.map_err(db_error)?;
        let name=parse_json(&profile_raw).ok().and_then(|x|field(&x,"name")).unwrap_or_default();
        let backup_available=confined_profile_delete_backup(state,Path::new(&backup)).is_ok();
        let backup_verified=verify_pid.as_deref()==Some(pid.as_str())&&deleted_profile_backup_binding_ok(state,&pid,&sha,&backup,&profile_raw);
        items.push(obj([("backupAvailable".to_owned(),JsonValue::Bool(backup_available)),("backupVerified".to_owned(),JsonValue::Bool(backup_verified)),("deletedAt".to_owned(),ni(deleted)),("name".to_owned(),s(name)),("payloadSha256".to_owned(),s(sha)),("profileId".to_owned(),s(pid)),("reason".to_owned(),s(reason)),("tombstoneId".to_owned(),s(tid))]));
    }
    Ok(obj([("items".to_owned(),JsonValue::Array(items)),("ok".to_owned(),JsonValue::Bool(true))]))
}

fn command_crud(conn:&mut Connection,command:&str,payload:&JsonValue)->Result<JsonValue,String>{
    let body=command.strip_prefix("desktop_").ok_or_else(||validation("Invalid entity command"))?;let (family,action)=body.rsplit_once('_').ok_or_else(||validation("Invalid entity command"))?;if entity_path(family).is_none()||!matches!(action,"create"|"update"|"delete"){return Err(validation("Unsupported entity command"));}let pid=required_string(payload,"profileId",256).map_err(|e|validation(format!("{command}: {e:?}")))?.to_owned();let expected=required_revision(payload).map_err(|_|validation(format!("{command} requires expectedRevision as a non-negative JSON-safe integer")))?;let current=profile_revision(conn,&pid)?;if current!=expected{return Err(conflict(format!("Profile revision conflict: expected {expected}, current {current}")));}let before=load_profile(conn,&pid)?;let mut after=before.clone();let eid=payload.get("entityId").and_then(JsonValue::as_str);let item=payload.get("item");let patch=payload.get("patch");let outcome=apply_entity_mutation(&mut after,family,action,eid,item,patch,&generated_id(family),now_ms()).map_err(|e|validation(format!("{e:?}")))?;
    if !outcome.changed{return Ok(obj([("deleted".to_owned(),JsonValue::Bool(false)),("ok".to_owned(),JsonValue::Bool(true)),("revision".to_owned(),n(current))]));}
    let introduced=newly_introduced_reference_issues(&before,&after).map_err(|e|integrity(format!("Reference audit failed: {e:?}")))?;if let Some(first)=introduced.first(){return Err(validation(if action=="delete"{format!("Entity is still referenced: {} ({}:{})",first.kind,first.source_collection,first.source_id)}else{format!("Operation would create broken reference: {} ({})",first.kind,first.ref_id)}));}
    let tx=conn.transaction_with_behavior(TransactionBehavior::Immediate).map_err(db_error)?;if action=="delete"{if let Some(removed)=outcome.entity.as_ref(){let raw=canonical_json(removed);let raw_sha=sha256_hex(raw.as_bytes());tx.execute("INSERT INTO entity_tombstones(tombstone_id,profile_id,collection_path,entity_id,deleted_at,raw_json,raw_sha256) VALUES(?,?,?,?,?,?,?)",params![generated_id("et"),pid,collection_key(entity_path(family).ok_or_else(||integrity("Validated entity family disappeared before tombstone write"))?),outcome.entity_id,now_ms() as i64,raw,raw_sha]).map_err(db_error)?;}}
    let revision=replace_profile_payload(&tx,&pid,&after,current)?;reindex_profile(&tx,&pid,&after)?;tx.commit().map_err(db_error)?;
    if action=="delete"{Ok(obj([("deleted".to_owned(),JsonValue::Bool(true)),("ok".to_owned(),JsonValue::Bool(true)),("revision".to_owned(),n(revision))]))}else{Ok(obj([("entity".to_owned(),outcome.entity.unwrap_or(JsonValue::Null)),("ok".to_owned(),JsonValue::Bool(true)),("revision".to_owned(),n(revision))]))}
}

fn normalized_compound_kind(payload:&JsonValue)->Result<String,String>{
    let raw=match payload.get("kind"){
        None|Some(JsonValue::Null)=>"ui_compound",
        Some(JsonValue::String(v))=>v.as_str(),
        Some(_)=>return Err(validation("desktop_apply_compound requires kind as a string <= 128 chars")),
    };
    if raw.chars().count()>128{return Err(validation("desktop_apply_compound requires kind as a string <= 128 chars"));}
    // dispatch_desktop_command() turns an explicitly empty string into
    // `ui_compound` before BorionDatabase normalizes/truncates the kind.
    if raw.is_empty(){return Ok("ui_compound".to_owned());}
    let trimmed=raw.trim();
    let out:String=trimmed.chars().take(80).collect();
    Ok(if out.is_empty(){"compound".to_owned()}else{out})
}

fn compound_path(operation:&JsonValue,index:usize)->Result<String,String>{
    let dotted=match operation.get("path"){
        Some(JsonValue::String(v))=>v.split('.').filter(|x|!x.is_empty()).collect::<Vec<_>>().join("."),
        Some(JsonValue::Array(values))=>{
            let mut parts=Vec::new();
            for value in values{
                let part=value.as_str().ok_or_else(||validation(format!("Compound operation #{index} path array must contain strings")))?;
                parts.push(part.to_owned());
            }
            parts.join(".")
        }
        _=>return Err(validation(format!("Compound operation #{index} requires path"))),
    };
    if !SYNCABLE_COLLECTION_PATHS.iter().any(|x|*x==dotted){return Err(validation(format!("Unsupported compound collection: {dotted}")));}
    Ok(dotted)
}

fn command_compound(conn:&mut Connection,payload:&JsonValue)->Result<JsonValue,String>{
    let pid=required_string(payload,"profileId",256).map_err(|e|validation(format!("desktop_apply_compound: {e:?}")))?.to_owned();
    let expected=required_revision(payload).map_err(|_|validation("desktop_apply_compound requires expectedRevision as a non-negative JSON-safe integer"))?;
    let ops=payload.get("operations").and_then(JsonValue::as_array).ok_or_else(||validation("desktop_apply_compound requires profileId + operations"))?;
    if ops.is_empty()||ops.len()>domain::COMPOUND_OPERATION_LIMIT{return Err(validation("Compound operation requires 1..256 operations"));}
    let kind=normalized_compound_kind(payload)?;
    let current=profile_revision(conn,&pid)?;
    if current!=expected{return Err(conflict(format!("Profile revision conflict: expected {expected}, current {current}")));}
    let before=load_profile(conn,&pid)?;
    let mut after=before.clone();
    let mut results=Vec::new();
    let mut deleted_rows=Vec::<(String,String,JsonValue)>::new();
    for (index,op) in ops.iter().enumerate(){
        if op.as_object().is_none(){return Err(validation(format!("Compound operation #{index} must be an object")));}
        let action=op.get("action").and_then(JsonValue::as_str).unwrap_or("").trim().to_ascii_lowercase();
        let dotted=compound_path(op,index)?;
        let parts:Vec<&str>=dotted.split('.').collect();
        let eid=op.get("entityId").and_then(JsonValue::as_str).map(str::trim);
        let outcome=apply_path_mutation(&mut after,&parts,&action,eid,op.get("item"),op.get("patch"),&generated_id("compound"),now_ms()).map_err(|e|validation(format!("Compound operation #{index}: {e:?}")))?;
        if !outcome.changed{return Err(validation(format!("Entity not found in {dotted}: {}",outcome.entity_id)));}
        if outcome.deleted{if let Some(raw)=outcome.entity.clone(){deleted_rows.push((dotted.clone(),outcome.entity_id.clone(),raw));}}
        let mut r=BTreeMap::new();r.insert("action".to_owned(),s(&action));r.insert("entityId".to_owned(),s(&outcome.entity_id));r.insert("path".to_owned(),s(&dotted));if !outcome.deleted{r.insert("entity".to_owned(),outcome.entity.unwrap_or(JsonValue::Null));}results.push(JsonValue::Object(r));
    }
    let introduced=newly_introduced_reference_issues(&before,&after).map_err(|e|integrity(format!("Reference audit failed: {e:?}")))?;
    if let Some(first)=introduced.first(){return Err(validation(format!("Compound operation would create broken reference: {} ({}:{} -> {}:{})",first.kind,first.source_collection,first.source_id,first.ref_collection,first.ref_id)));}
    let drops=detect_suspicious_profile_drop(&before,&after);
    for reason in &drops{let explicit=deleted_rows.iter().filter(|(path,_,_)|path==&reason.key).count();let required=reason.before.saturating_sub(reason.after);if explicit<required{return Err(integrity(format!("Suspicious compound data drop blocked: {} {}→{}",reason.key,reason.before,reason.after)));}}
    let before_sha=sha256_hex(canonical_json(&before).as_bytes());let after_sha=sha256_hex(canonical_json(&after).as_bytes());let operation_id=generated_id("op");
    let tx=conn.transaction_with_behavior(TransactionBehavior::Immediate).map_err(db_error)?;
    for (path,eid,removed) in &deleted_rows{let raw=canonical_json(removed);let raw_sha=sha256_hex(raw.as_bytes());tx.execute("INSERT INTO entity_tombstones(tombstone_id,profile_id,collection_path,entity_id,deleted_at,raw_json,raw_sha256) VALUES(?,?,?,?,?,?,?)",params![generated_id("et"),pid,path,eid,now_ms() as i64,raw,raw_sha]).map_err(db_error)?;}
    let revision=replace_profile_payload(&tx,&pid,&after,current)?;
    let normalized=reindex_profile(&tx,&pid,&after)?;
    let expected_normalized=expected_normalized_object_count(&after);
    if normalized!=expected_normalized{return Err(integrity(format!("Normalized entity count mismatch during compound save: expected {expected_normalized}, indexed {normalized}")));}
    let audit=obj([("afterSha256".to_owned(),s(&after_sha)),("beforeSha256".to_owned(),s(&before_sha)),("kind".to_owned(),s(&kind)),("operationCount".to_owned(),n(ops.len() as u64)),("operationId".to_owned(),s(&operation_id)),("operations".to_owned(),JsonValue::Array(results.iter().map(|x|{let mut m=BTreeMap::new();for k in ["action","path","entityId"]{if let Some(v)=x.get(k){m.insert(k.to_owned(),v.clone());}}JsonValue::Object(m)}).collect())),("profileId".to_owned(),s(&pid)),("revisionAfter".to_owned(),n(revision)),("revisionBefore".to_owned(),n(current))]);
    tx.execute("INSERT INTO compound_operations(operation_id,profile_id,kind,operation_count,before_sha256,after_sha256,created_at,raw_json) VALUES(?,?,?,?,?,?,?,?)",params![operation_id,pid,kind,ops.len() as i64,before_sha,after_sha,now_ms() as i64,canonical_json(&audit)]).map_err(db_error)?;
    tx.commit().map_err(db_error)?;
    Ok(obj([("afterSha256".to_owned(),s(after_sha)),("beforeSha256".to_owned(),s(before_sha)),("kind".to_owned(),s(kind)),("normalizedEntities".to_owned(),n(normalized as u64)),("ok".to_owned(),JsonValue::Bool(true)),("operationCount".to_owned(),n(ops.len() as u64)),("operationId".to_owned(),s(operation_id)),("profileId".to_owned(),s(pid)),("referenceIntegrity".to_owned(),reference_report(&after)?),("results".to_owned(),JsonValue::Array(results)),("revision".to_owned(),n(revision))]))
}

fn command_list_compound(conn:&Connection,payload:&JsonValue)->Result<JsonValue,String>{
    let pid=required_string(payload,"profileId",256).map_err(|e|validation(format!("desktop_list_compound_operations: {e:?}")))?;let limit=match payload.get("limit"){None|Some(JsonValue::Null)=>50,Some(v)=>v.as_u64_exact().filter(|x|*x>=1&&*x<=500).ok_or_else(||validation("desktop_list_compound_operations requires limit as an integer from 1 to 500"))? as i64};let mut stmt=conn.prepare("SELECT raw_json FROM compound_operations WHERE profile_id=? ORDER BY created_at DESC,operation_id DESC LIMIT ?").map_err(db_error)?;let rows=stmt.query_map(params![pid,limit],|r|r.get::<_,String>(0)).map_err(db_error)?;let mut operations=Vec::new();for row in rows{operations.push(parse_stored(&row.map_err(db_error)?,"Compound operation audit row")?);}Ok(obj([("ok".to_owned(),JsonValue::Bool(true)),("operations".to_owned(),JsonValue::Array(operations))]))
}


fn command_create_backup(state:&AppState,conn:&Connection,payload:&JsonValue)->Result<JsonValue,String>{
    let reason=match payload.get("reason"){None|Some(JsonValue::Null)=>"manual",Some(v)=>v.as_str().filter(|x|x.len()<=256).ok_or_else(||validation("desktop_create_backup requires reason as a string <= 256 chars"))?};let backup_type=backup::sanitize_backup_type(if reason.is_empty(){"manual"}else{reason});let nonce=now_ms().wrapping_add(ID_SEQUENCE.fetch_add(1,Ordering::Relaxed));let path=backup::backup_path_for(&state.backup_dir,&backup_type,nonce);let manifest=backup::create_backup(conn,&path,&backup_type,now_ms())?;let rotation=backup::rotate_managed_backups(&state.backup_dir,nonce.wrapping_add(1000));if !path.is_file(){return Err(integrity("Newly created backup was unexpectedly removed by rotation"));}Ok(obj([("manifest".to_owned(),manifest),("ok".to_owned(),JsonValue::Bool(true)),("path".to_owned(),s(path.to_string_lossy().into_owned())),("rotation".to_owned(),rotation)]))
}

fn command_delete_profile(state:&AppState,conn:&mut Connection,payload:&JsonValue)->Result<JsonValue,String>{
    let pid=required_string(payload,"profileId",256).map_err(|e|validation(format!("desktop_delete_profile: {e:?}")))?.to_owned();let expected=required_revision(payload).map_err(|_|validation("desktop_delete_profile requires expectedRevision as a non-negative JSON-safe integer"))?;let reason=match payload.get("reason"){None|Some(JsonValue::Null)=>"user_delete",Some(v)=>v.as_str().filter(|x|x.len()<=256).ok_or_else(||validation("desktop_delete_profile requires reason as a string <= 256 chars"))?};let current=profile_revision(conn,&pid)?;if current!=expected{return Err(conflict(format!("Profile revision conflict: expected {expected}, current {current}")));}
    let profile_raw:String=conn.query_row("SELECT raw_json FROM profiles WHERE id=?",[pid.as_str()],|r|r.get(0)).optional().map_err(db_error)?.ok_or_else(||validation("Profile not found"))?;let payload_raw:String=conn.query_row("SELECT raw_json FROM profile_payloads WHERE profile_id=?",[pid.as_str()],|r|r.get(0)).map_err(db_error)?;let payload_sha=sha256_hex(payload_raw.as_bytes());let nonce=now_ms().wrapping_add(ID_SEQUENCE.fetch_add(1,Ordering::Relaxed));let backup_path=backup::backup_path_for(&state.profile_delete_backup_dir,&format!("pre-delete-profile-{pid}"),nonce);backup::create_backup(conn,&backup_path,"pre-profile-delete",now_ms())?;let mut backup_cleanup=DeleteBackupCleanup::new(backup_path.clone());
    let tombstone=generated_id("pt");let tx=conn.transaction_with_behavior(TransactionBehavior::Immediate).map_err(db_error)?;tx.execute("INSERT INTO profile_tombstones(tombstone_id,profile_id,deleted_at,profile_raw_json,payload_raw_json,payload_sha256,backup_path,reason) VALUES(?,?,?,?,?,?,?,?)",params![tombstone,pid,now_ms() as i64,profile_raw,payload_raw,payload_sha,backup_path.to_string_lossy().into_owned(),if reason.is_empty(){"user_delete"}else{reason}]).map_err(db_error)?;tx.execute("DELETE FROM profiles WHERE id=?",[pid.as_str()]).map_err(db_error)?;let mut config=meta_get(&tx,"config",obj([]))?;if let Some(map)=config.as_object_mut(){let order=map.get("profileOrder").and_then(JsonValue::as_array).unwrap_or(&[]).iter().filter_map(|x|x.as_str()).filter(|x| *x != pid.as_str()).map(s).collect();map.insert("profileOrder".to_owned(),JsonValue::Array(order));}meta_set(&tx,"config",&config)?;tx.commit().map_err(db_error)?;backup_cleanup.disarm();Ok(obj([("backup".to_owned(),s(backup_path.to_string_lossy().into_owned())),("deleted".to_owned(),JsonValue::Bool(true)),("ok".to_owned(),JsonValue::Bool(true)),("profileId".to_owned(),s(pid))]))
}

fn restore_receipt_key(tombstone_id:&str)->String{format!("profileRestoreReceipt:{tombstone_id}")}

fn command_restore_deleted_profile(state:&AppState,conn:&mut Connection,payload:&JsonValue)->Result<JsonValue,String>{
    let tid=required_string(payload,"tombstoneId",256).map_err(|e|validation(format!("desktop_restore_deleted_profile: {e:?}")))?.to_owned();
    let row:Option<(String,String,String,String)>=conn.query_row("SELECT profile_id,payload_sha256,backup_path,profile_raw_json FROM profile_tombstones WHERE tombstone_id=?",[tid.as_str()],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).optional().map_err(db_error)?;
    if row.is_none(){
        let marker=match meta_get(conn,&restore_receipt_key(&tid),JsonValue::Null)?{
            JsonValue::Null=>meta_get(conn,"lastProfileRestore",obj([]))?,
            value=>value,
        };
        if marker.get("tombstoneId").and_then(JsonValue::as_str)==Some(tid.as_str()){
            let pid=marker.get("profileId").and_then(JsonValue::as_str).unwrap_or("");
            let expected_sha=marker.get("payloadSha256").and_then(JsonValue::as_str).unwrap_or("");
            let expected_revision=marker.get("revision").and_then(JsonValue::as_u64_exact);
            let current:Option<(String,String,i64)>=conn.query_row("SELECT raw_json,sha256,revision FROM profile_payloads WHERE profile_id=?",[pid],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional().map_err(db_error)?;
            let live:Option<i64>=conn.query_row("SELECT 1 FROM profiles WHERE id=?",[pid],|r|r.get(0)).optional().map_err(db_error)?;
            if let (Some((raw,stored_sha,revision)),Some(_),Some(expected_revision))=(current,live,expected_revision){
                if u64::try_from(revision).ok()==Some(expected_revision)&&stored_sha==expected_sha&&sha256_hex(raw.as_bytes())==expected_sha{
                    return Ok(obj([("backup".to_owned(),s(marker.get("backup").and_then(JsonValue::as_str).unwrap_or(""))),("ok".to_owned(),JsonValue::Bool(true)),("profileId".to_owned(),s(pid)),("revision".to_owned(),ni(revision)),("tombstoneConsumed".to_owned(),JsonValue::Bool(true)),("tombstoneId".to_owned(),s(tid))]));
                }
            }
        }
        return Err(validation("Profile tombstone not found"));
    }
    let(pid,tomb_sha,backup_raw,tomb_profile_raw)=row.ok_or_else(||validation("Profile tombstone not found"))?;let exists:Option<i64>=conn.query_row("SELECT 1 FROM profiles WHERE id=?",[pid.as_str()],|r|r.get(0)).optional().map_err(db_error)?;if exists.is_some(){return Err(validation("Profile already exists; refusing duplicate restore"));}let backup_path=confined_profile_delete_backup(state,Path::new(&backup_raw)).map_err(|_|validation("Pre-delete backup is missing or outside the host-owned recovery directory; deleted profile restore is blocked"))?;
    let nonce=now_ms().wrapping_add(ID_SEQUENCE.fetch_add(1,Ordering::Relaxed));let snapshot=state.profile_delete_backup_dir.join(format!("restore-verify-{nonce}.sqlite"));let cleanup=TempSqliteCleanup::new(snapshot.clone());let(_manifest,_size,_sha)=backup::extract_verified_database(&backup_path,&snapshot,nonce)?;let src=Connection::open_with_flags(&snapshot,OpenFlags::SQLITE_OPEN_READ_ONLY).map_err(db_error)?;let profile_raw:String=src.query_row("SELECT raw_json FROM profiles WHERE id=?",[pid.as_str()],|r|r.get(0)).optional().map_err(db_error)?.ok_or_else(||integrity("Pre-delete backup does not contain the deleted profile"))?;let payload_row:(String,String,i64)=src.query_row("SELECT raw_json,sha256,revision FROM profile_payloads WHERE profile_id=?",[pid.as_str()],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).map_err(db_error)?;drop(src);drop(cleanup);if sha256_hex(payload_row.0.as_bytes())!=payload_row.1||payload_row.1!=tomb_sha{return Err(integrity("Deleted profile payload does not match tombstone/backup integrity metadata"));}let profile=parse_stored(&profile_raw,"Deleted profile metadata")?;let data=parse_stored(&payload_row.0,"Deleted profile payload")?;if profile_raw!=tomb_profile_raw{return Err(integrity("Deleted profile metadata does not match tombstone/backup integrity metadata"));}if canonical_json(&data)!=payload_row.0{return Err(integrity("Deleted profile backup payload is not canonical JSON"));}if profile.get("id").and_then(JsonValue::as_str)!=Some(pid.as_str())||data.as_object().is_none(){return Err(integrity("Deleted profile backup metadata is inconsistent"));}
    let tx=conn.transaction_with_behavior(TransactionBehavior::Immediate).map_err(db_error)?;tx.execute("INSERT INTO profiles(id,name,email,cloud,created_at,updated_at,raw_json) VALUES(?,?,?,?,?,?,?)",params![pid,field(&profile,"name").unwrap_or_default(),field(&profile,"email").unwrap_or_default(),if json_truthy(profile.get("cloud")){1}else{0},scalar_text(profile.get("createdAt")),scalar_text(profile.get("updatedAt")),profile_raw]).map_err(db_error)?;let digest=sha256_hex(payload_row.0.as_bytes());tx.execute("INSERT INTO profile_payloads(profile_id,raw_json,sha256,updated_at,revision) VALUES(?,?,?,?,?)",params![pid,payload_row.0,digest,now_ms() as i64,payload_row.2]).map_err(db_error)?;reindex_profile(&tx,&pid,&data)?;let mut config=meta_get(&tx,"config",obj([]))?;if let Some(map)=config.as_object_mut(){let mut order=map.get("profileOrder").and_then(JsonValue::as_array).unwrap_or(&[]).iter().filter_map(|x|x.as_str()).filter(|x| *x != pid.as_str()).map(s).collect::<Vec<_>>();order.push(s(&pid));map.insert("profileOrder".to_owned(),JsonValue::Array(order));}meta_set(&tx,"config",&config)?;let restore_receipt=obj([("at".to_owned(),n(now_ms())),("backup".to_owned(),s(backup_path.to_string_lossy().into_owned())),("payloadSha256".to_owned(),s(&tomb_sha)),("profileId".to_owned(),s(&pid)),("revision".to_owned(),ni(payload_row.2)),("source".to_owned(),s("verified-pre-delete-backup")),("tombstoneId".to_owned(),s(&tid))]);meta_set(&tx,"lastProfileRestore",&restore_receipt)?;meta_set(&tx,&restore_receipt_key(&tid),&restore_receipt)?;let consumed=tx.execute("DELETE FROM profile_tombstones WHERE tombstone_id=?",[tid.as_str()]).map_err(db_error)?;if consumed!=1{return Err(integrity("Restored profile tombstone disappeared before consume"));}let health=command_health(&tx)?;if health.get("ok")!=Some(&JsonValue::Bool(true)){return Err(integrity("Database health check failed before profile restore commit"));}tx.commit().map_err(db_error)?;Ok(obj([("backup".to_owned(),s(backup_path.to_string_lossy().into_owned())),("ok".to_owned(),JsonValue::Bool(true)),("profileId".to_owned(),s(pid)),("revision".to_owned(),ni(payload_row.2)),("tombstoneConsumed".to_owned(),JsonValue::Bool(true)),("tombstoneId".to_owned(),s(tid))]))
}

fn dispatch_inner(state:&AppState,command:&str,payload:JsonValue)->Result<JsonValue,String>{
    let mut conn=open_database(&state.db_path)?;
    match command {
        "desktop_load_account"=>command_load_account(&conn),
        "desktop_health_check"=>command_health(&conn),
        "desktop_audit_references"=>command_audit(&conn,&payload),
        "desktop_save_profile"=>{let pid=required_string(&payload,"profileId",256).map_err(|e|validation(format!("desktop_save_profile: {e:?}")))?.to_owned();let expected=required_revision(&payload).map_err(|_|validation("desktop_save_profile requires expectedRevision as a non-negative JSON-safe integer"))?;let data=payload.get("data").cloned().ok_or_else(||validation("desktop_save_profile requires profileId + data"))?;save_profile_impl(&mut conn,&pid,data,expected)},
        "desktop_save_profiles"=>command_save_profiles(&mut conn,&payload),
        "desktop_save_config"=>command_save_config(&mut conn,&payload),
        "desktop_create_profile"=>command_create_profile(&mut conn,&payload),
        "desktop_list_deleted_profiles"=>command_list_deleted_profiles(state,&conn,&payload),
        "desktop_apply_compound"=>command_compound(&mut conn,&payload),
        "desktop_list_compound_operations"=>command_list_compound(&conn,&payload),
        "desktop_delete_profile"=>command_delete_profile(state,&mut conn,&payload),
        "desktop_restore_deleted_profile"=>command_restore_deleted_profile(state,&mut conn,&payload),
        "desktop_create_backup"=>command_create_backup(state,&conn,&payload),
        other if other.starts_with("desktop_")=>command_crud(&mut conn,other,&payload),
        _=>Err(validation(format!("Unsupported Desktop command: {command}"))),
    }
}

pub fn dispatch_raw(state:&AppState,command:&str,request:Request)->Result<Response,String>{
    let payload=parse_payload(request)?;response(dispatch_inner(state,command,payload)?)
}

#[cfg(test)]
mod tests {
    use super::*;
    use borion_native_core_contract::ENTITY_FAMILIES;

    fn test_root(label: &str) -> PathBuf {
        std::env::temp_dir().join(format!(
            "borion_tauri_{label}_{}_{}",
            std::process::id(),
            ID_SEQUENCE.fetch_add(1, Ordering::Relaxed)
        ))
    }

    fn rev(value: &JsonValue) -> u64 {
        value.get("revision").and_then(JsonValue::as_u64_exact).expect("command response revision")
    }

    fn call(state: &AppState, command: &str, payload: JsonValue) -> JsonValue {
        dispatch_inner(state, command, payload).unwrap_or_else(|error| panic!("{command} failed: {error}"))
    }

    fn compiled_smoke_pass(command: &str) {
        println!("BORION_COMPILED_SMOKE_PASS:{command}");
    }

    fn contract_v4_pass(command: &str) {
        println!("BORION_CONTRACT_V4_PASS:{command}");
    }

    fn contract_vectors() -> JsonValue {
        parse_json(include_str!("../../port-contract/core-v6-vectors.json")).expect("frozen contract-v4 vectors must parse")
    }

    fn assert_shape_keys(response: &JsonValue, shape: &JsonValue, command: &str) {
        let mut expected=shape.get("keys").and_then(JsonValue::as_array).expect("shape keys").iter()
            .map(|v|v.as_str().expect("shape key string").to_owned()).collect::<Vec<_>>();
        let mut actual=response.as_object().unwrap_or_else(||panic!("{command} response must be an object")).keys().cloned().collect::<Vec<_>>();
        expected.sort(); actual.sort();
        assert_eq!(actual,expected,"contract-v4 response shape mismatch for {command}");
    }

    fn assert_fixed_contract_v4(vectors: &JsonValue, command: &str, response: &JsonValue) {
        let row=vectors.get("fixedCommandTranscript").and_then(|v|v.get("commands")).and_then(JsonValue::as_array)
            .and_then(|rows|rows.iter().find(|row|row.get("command").and_then(JsonValue::as_str)==Some(command)))
            .unwrap_or_else(||panic!("missing fixed contract vector for {command}"));
        assert_eq!(row.get("ok"),Some(&JsonValue::Bool(true)),"frozen fixed command is not oracle-approved: {command}");
        assert_shape_keys(response,row.get("shape").expect("fixed shape"),command);
    }

    fn assert_crud_contract_v4(vectors: &JsonValue, family: &str, action: &str, response: &JsonValue) {
        let row=vectors.get("crudTranscript").and_then(|v|v.get("families")).and_then(JsonValue::as_array)
            .and_then(|rows|rows.iter().find(|row|row.get("family").and_then(JsonValue::as_str)==Some(family)))
            .unwrap_or_else(||panic!("missing CRUD contract vector for {family}"));
        let (shape_key,revision_key)=match action {
            "create"=>("createShape","revisionAfterCreate"),
            "update"=>("updateShape","revisionAfterUpdate"),
            "delete"=>("deleteShape","revisionAfterDelete"),
            _=>panic!("unsupported CRUD action {action}"),
        };
        let command=format!("desktop_{family}_{action}");
        assert_shape_keys(response,row.get(shape_key).expect("CRUD shape"),&command);
        assert_eq!(response.get("revision").and_then(JsonValue::as_u64_exact),row.get(revision_key).and_then(JsonValue::as_u64_exact),"contract-v4 revision mismatch for {command}");
    }

    #[test]
    fn oracle_parity_empty_compound_kind_is_ui_compound() {
        let root=test_root("empty_kind");
        let _=std::fs::remove_dir_all(&root);
        let state=initialize_state(root.join("data/borion.sqlite"),root.join("backups"),root.join("delete")).unwrap();
        let created=call(&state,"desktop_create_profile",obj([("profile".to_owned(),obj([("id".to_owned(),s("p"))]))]));
        assert_eq!(rev(&created),1);
        let result=call(&state,"desktop_apply_compound",obj([
            ("expectedRevision".to_owned(),n(1)),
            ("kind".to_owned(),s("")),
            ("operations".to_owned(),JsonValue::Array(vec![obj([
                ("action".to_owned(),s("create")),
                ("item".to_owned(),obj([("id".to_owned(),s("tag-1"))])),
                ("path".to_owned(),s("tags")),
            ])])),
            ("profileId".to_owned(),s("p")),
        ]));
        assert_eq!(result.get("kind").and_then(JsonValue::as_str),Some("ui_compound"));
        let _=std::fs::remove_dir_all(&root);
    }

    #[test]
    fn preference_save_reconstructs_missing_profile_order_instead_of_erasing_it() {
        let root=test_root("config_order");
        let _=std::fs::remove_dir_all(&root);
        let state=initialize_state(root.join("data/borion.sqlite"),root.join("backups"),root.join("delete")).unwrap();
        call(&state,"desktop_create_profile",obj([("profile".to_owned(),obj([("id".to_owned(),s("p1"))]))]));
        call(&state,"desktop_create_profile",obj([("profile".to_owned(),obj([("id".to_owned(),s("p2"))]))]));
        let conn=open_database(&state.db_path).unwrap();
        meta_set(&conn,"config",&obj([("theme".to_owned(),s("light"))])).unwrap();
        drop(conn);
        let result=call(&state,"desktop_save_config",obj([("config".to_owned(),obj([("theme".to_owned(),s("dark"))]))]));
        let order=result.get("config").and_then(|x|x.get("profileOrder")).and_then(JsonValue::as_array).unwrap();
        assert_eq!(order.len(),2);
        assert_eq!(order[0].as_str(),Some("p1"));
        assert_eq!(order[1].as_str(),Some("p2"));
        let _=std::fs::remove_dir_all(&root);
    }

    #[test]
    fn profile_cloud_metadata_uses_python_json_truthiness() {
        let root=test_root("cloud_truthy");
        let _=std::fs::remove_dir_all(&root);
        let state=initialize_state(root.join("data/borion.sqlite"),root.join("backups"),root.join("delete")).unwrap();
        call(&state,"desktop_create_profile",obj([("profile".to_owned(),obj([
            ("cloud".to_owned(),n(1)),("id".to_owned(),s("p"))
        ]))]));
        let conn=open_database(&state.db_path).unwrap();
        let cloud:i64=conn.query_row("SELECT cloud FROM profiles WHERE id='p'",[],|row|row.get(0)).unwrap();
        assert_eq!(cloud,1);
        let _=std::fs::remove_dir_all(&root);
    }

    #[test]
    fn contract_v4_structured_negative_transcript_is_fail_closed() {
        let root = test_root("negative_contract");
        let _ = std::fs::remove_dir_all(&root);
        let state = initialize_state(root.join("data/borion.sqlite"), root.join("backups"), root.join("delete")).expect("initialize negative-contract state");
        let created = call(&state, "desktop_create_profile", obj([
            ("profile".to_owned(), obj([("id".to_owned(), s("p1")), ("name".to_owned(), s("Negative parity"))])),
            ("data".to_owned(), obj([
                ("transacoes".to_owned(), JsonValue::Array(vec![obj([("id".to_owned(), s("tx1a"))])])),
                ("tags".to_owned(), JsonValue::Array(vec![])),
            ])),
        ]));
        let rev = rev(&created);
        let cases: Vec<(&str,&str,JsonValue)> = vec![
            ("revision-string","desktop_transaction_delete",obj([("profileId".to_owned(),s("p1")),("entityId".to_owned(),s("tx1a")),("expectedRevision".to_owned(),s(rev.to_string()))])),
            ("revision-bool","desktop_transaction_delete",obj([("profileId".to_owned(),s("p1")),("entityId".to_owned(),s("tx1a")),("expectedRevision".to_owned(),JsonValue::Bool(true))])),
            ("revision-float","desktop_transaction_delete",obj([("profileId".to_owned(),s("p1")),("entityId".to_owned(),s("tx1a")),("expectedRevision".to_owned(),JsonValue::Number(format!("{}.0",rev)))])),
            ("revision-negative","desktop_transaction_delete",obj([("profileId".to_owned(),s("p1")),("entityId".to_owned(),s("tx1a")),("expectedRevision".to_owned(),JsonValue::Number("-1".to_owned()))])),
            ("profile-id-number","desktop_transaction_delete",obj([("profileId".to_owned(),n(1)),("entityId".to_owned(),s("tx1a")),("expectedRevision".to_owned(),n(rev))])),
            ("entity-id-number","desktop_transaction_delete",obj([("profileId".to_owned(),s("p1")),("entityId".to_owned(),n(123)),("expectedRevision".to_owned(),n(rev))])),
            ("compound-limit-string","desktop_list_compound_operations",obj([("profileId".to_owned(),s("p1")),("limit".to_owned(),s("10"))])),
            ("compound-limit-zero","desktop_list_compound_operations",obj([("profileId".to_owned(),s("p1")),("limit".to_owned(),n(0))])),
            ("compound-limit-over","desktop_list_compound_operations",obj([("profileId".to_owned(),s("p1")),("limit".to_owned(),n(501))])),
            ("backup-reason-object","desktop_create_backup",obj([("reason".to_owned(),obj([("bad".to_owned(),JsonValue::Bool(true))]))])),
            ("backup-reason-overlong","desktop_create_backup",obj([("reason".to_owned(),s("x".repeat(257)))])),
            ("save-config-array","desktop_save_config",obj([("config".to_owned(),JsonValue::Array(vec![]))])),
            ("save-profiles-object","desktop_save_profiles",obj([("profiles".to_owned(),obj([]))])),
            ("audit-profile-number","desktop_audit_references",obj([("profileId".to_owned(),n(123))])),
            ("create-item-missing","desktop_transaction_create",obj([("profileId".to_owned(),s("p1")),("expectedRevision".to_owned(),n(rev))])),
            ("update-patch-missing","desktop_transaction_update",obj([("profileId".to_owned(),s("p1")),("entityId".to_owned(),s("tx1a")),("expectedRevision".to_owned(),n(rev))])),
            ("delete-revision-missing","desktop_transaction_delete",obj([("profileId".to_owned(),s("p1")),("entityId".to_owned(),s("tx1a"))])),
            ("compound-empty","desktop_apply_compound",obj([("profileId".to_owned(),s("p1")),("operations".to_owned(),JsonValue::Array(vec![])),("expectedRevision".to_owned(),n(rev))])),
            ("create-profile-nonobject","desktop_create_profile",obj([("profile".to_owned(),JsonValue::Array(vec![]))])),
            ("restore-tombstone-missing","desktop_restore_deleted_profile",obj([])),
        ];
        let vectors=contract_vectors();
        let transcript=vectors.get("commandNegativeTranscript").and_then(JsonValue::as_object).expect("negative transcript");
        assert_eq!(transcript.get("caseCount").and_then(JsonValue::as_u64_exact),Some(cases.len() as u64));
        let frozen=transcript.get("cases").and_then(JsonValue::as_array).expect("negative cases");
        for (index,(name,command,payload)) in cases.into_iter().enumerate(){
            assert_eq!(frozen[index].get("name").and_then(JsonValue::as_str),Some(name));
            assert_eq!(frozen[index].get("command").and_then(JsonValue::as_str),Some(command));
            assert_eq!(frozen[index].get("errorType").and_then(JsonValue::as_str),Some("ValidationError"));
            let error=dispatch_inner(&state,command,payload).expect_err("negative contract case must fail closed");
            assert!(error.starts_with("ValidationError:"),"{name}/{command} returned unexpected error: {error}");
            println!("BORION_NEGATIVE_CONTRACT_V4_PASS:{name}");
        }
        let _=std::fs::remove_dir_all(&root);
    }

    #[test]
    fn restore_health_failure_is_atomic_and_leaves_profile_deleted() {
        let root=test_root("restore_atomic"); let _=std::fs::remove_dir_all(&root);
        let state=initialize_state(root.join("data/borion.sqlite"),root.join("backups"),root.join("delete")).expect("state");
        let p1=call(&state,"desktop_create_profile",obj([("profile".to_owned(),obj([("id".to_owned(),s("p1")),("name".to_owned(),s("P1"))]))]));
        let _sentinel=call(&state,"desktop_create_profile",obj([("profile".to_owned(),obj([("id".to_owned(),s("sentinel")),("name".to_owned(),s("Sentinel"))]))]));
        let deleted=call(&state,"desktop_delete_profile",obj([("profileId".to_owned(),s("p1")),("expectedRevision".to_owned(),n(rev(&p1)))]));
        assert_eq!(deleted.get("deleted"),Some(&JsonValue::Bool(true)));
        let tombstones=call(&state,"desktop_list_deleted_profiles",obj([]));
        let tid=tombstones.get("items").and_then(JsonValue::as_array).and_then(|x|x.first()).and_then(|x|x.get("tombstoneId")).and_then(JsonValue::as_str).expect("tombstone").to_owned();
        {
            let conn=open_database(&state.db_path).unwrap();
            conn.execute("UPDATE app_meta SET value_json='{}' WHERE key=?",[derived_meta_key("sentinel")]).unwrap();
        }
        let err=dispatch_inner(&state,"desktop_restore_deleted_profile",obj([("tombstoneId".to_owned(),s(&tid))])).expect_err("corrupt existing derived fingerprint must block restore");
        assert!(err.contains("Derived SQLite index fingerprint mismatch"),"unexpected restore error: {err}");
        let conn=open_database(&state.db_path).unwrap();
        let exists:Option<i64>=conn.query_row("SELECT 1 FROM profiles WHERE id='p1'",[],|r|r.get(0)).optional().unwrap();
        assert!(exists.is_none(),"failed restore must rollback inserted profile");
        let tomb:Option<i64>=conn.query_row("SELECT 1 FROM profile_tombstones WHERE tombstone_id=?",[tid],|r|r.get(0)).optional().unwrap();
        assert!(tomb.is_some(),"failed restore must preserve tombstone");
        let _=std::fs::remove_dir_all(&root);
    }

    #[test]
    fn schema_migration_failure_rolls_back_all_ddl() {
        let root=unique_test_dir("migration-rollback");
        fs::create_dir_all(&root).unwrap();
        let db=root.join("rollback.sqlite");
        let mut conn=Connection::open(&db).unwrap();
        let err=migrate_schema_transactional(&mut conn,true).expect_err("injected migration must fail");
        assert!(err.contains("Injected schema-migration failure"));
        let profile_table:Option<String>=conn.query_row(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='profiles'",[],|r|r.get(0)
        ).optional().unwrap();
        let migrations_table:Option<String>=conn.query_row(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'",[],|r|r.get(0)
        ).optional().unwrap();
        assert!(profile_table.is_none(),"partial DDL survived failed migration");
        assert!(migrations_table.is_none(),"migration ledger survived failed migration");
        drop(conn);
        let _=fs::remove_dir_all(root);
    }

    #[test]
    fn legacy_falsey_scalar_fields_match_python_or_fallback_semantics() {
        let root=test_root("legacy_scalar_parity"); let _=std::fs::remove_dir_all(&root);
        let state=initialize_state(root.join("data/borion.sqlite"),root.join("backups"),root.join("delete")).expect("state");
        // Python create_profile treats explicit data:null like omitted data and stringifies
        // a truthy scalar id before storing canonical profile metadata.
        let created=call(&state,"desktop_create_profile",obj([
            ("data".to_owned(),JsonValue::Null),
            ("profile".to_owned(),obj([("id".to_owned(),JsonValue::Number("7".to_owned())),("name".to_owned(),s("Legacy"))])),
        ]));
        assert_eq!(created.get("profile").and_then(|p|p.get("id")).and_then(JsonValue::as_str),Some("7"));
        let revision=rev(&created);
        let data=obj([
            ("contas".to_owned(),JsonValue::Array(vec![obj([
                ("id".to_owned(),s("a1")),("nome".to_owned(),JsonValue::Bool(false)),("name".to_owned(),s("Account fallback")),
                ("banco".to_owned(),JsonValue::Number("0".to_owned())),("bank".to_owned(),s("Bank fallback")),("saldo".to_owned(),n(0)),
            ])])),
            ("reservas".to_owned(),obj([
                ("boxes".to_owned(),JsonValue::Array(vec![obj([("id".to_owned(),s("rb")),("nome".to_owned(),JsonValue::Bool(false)),("name".to_owned(),s("Reserve fallback")),("saldo".to_owned(),n(0))])])),
                ("moves".to_owned(),JsonValue::Array(vec![obj([
                    ("id".to_owned(),s("rm")),("boxId".to_owned(),JsonValue::Number("0".to_owned())),("reservaId".to_owned(),s("rb")),
                    ("data".to_owned(),JsonValue::Bool(false)),("date".to_owned(),s("2026-01-02")),("valor".to_owned(),n(1)),
                ])])),
            ])),
            ("transacoes".to_owned(),JsonValue::Array(vec![obj([
                ("id".to_owned(),s("t1")),("tipo".to_owned(),JsonValue::Bool(false)),("nome".to_owned(),s("")),("descricao".to_owned(),s("fallback")),
                ("data".to_owned(),JsonValue::Number("0".to_owned())),("categoria".to_owned(),JsonValue::Bool(false)),("valor".to_owned(),n(1)),("accountId".to_owned(),s("a1")),
            ])])),
        ]);
        let saved=call(&state,"desktop_save_profile",obj([("profileId".to_owned(),s("7")),("expectedRevision".to_owned(),n(revision)),("data".to_owned(),data)]));
        assert_eq!(rev(&saved),revision+1);
        let conn=open_database(&state.db_path).unwrap();
        let tx:(String,String,String,String)=conn.query_row("SELECT kind,name,tx_date,category FROM transactions WHERE profile_id='7' AND id='t1'",[],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).unwrap();
        assert_eq!(tx,("".to_owned(),"fallback".to_owned(),"".to_owned(),"".to_owned()));
        let account:(String,String)=conn.query_row("SELECT name,bank FROM accounts WHERE profile_id='7' AND id='a1'",[],|r|Ok((r.get(0)?,r.get(1)?))).unwrap();
        assert_eq!(account,("Account fallback".to_owned(),"Bank fallback".to_owned()));
        let reserve:(Option<String>,String)=conn.query_row("SELECT box_id,move_date FROM reserve_moves WHERE profile_id='7' AND id='rm'",[],|r|Ok((r.get(0)?,r.get(1)?))).unwrap();
        assert_eq!(reserve,(Some("rb".to_owned()),"2026-01-02".to_owned()));
        let _=std::fs::remove_dir_all(&root);
    }

    #[test]
    fn sqlite_dispatcher_smokes_all_46_source_paths_and_profile_recovery() {
        let root = test_root("all_commands");
        let _ = std::fs::remove_dir_all(&root);
        let state = initialize_state(
            root.join("data/borion.sqlite"),
            root.join("backups"),
            root.join("profile-delete-backups"),
).expect("initialize isolated native state");
        let vectors=contract_vectors();

        let created = call(&state, "desktop_create_profile", obj([
            ("profile".to_owned(), obj([
                ("id".to_owned(), s("smoke-profile")),
                ("name".to_owned(), s("Rust smoke")),
            ])),
        ]));
        let mut revision = rev(&created);
        assert_eq!(revision, 1);
        assert_fixed_contract_v4(&vectors,"desktop_create_profile",&created);
        contract_v4_pass("desktop_create_profile");
        compiled_smoke_pass("desktop_create_profile");

        // Exercise every entity family through the same dispatcher used by Tauri.
        for (index, (family, _path)) in ENTITY_FAMILIES.iter().enumerate() {
            let entity_id = format!("{family}-smoke-{index}");
            let create_command = format!("desktop_{family}_create");
            let update_command = format!("desktop_{family}_update");
            let delete_command = format!("desktop_{family}_delete");

            let created = call(&state, &create_command, obj([
                ("expectedRevision".to_owned(), n(revision)),
                ("item".to_owned(), obj([
                    ("id".to_owned(), s(&entity_id)),
                    ("name".to_owned(), s("created")),
                ])),
                ("profileId".to_owned(), s("smoke-profile")),
            ]));
            let prior_revision = revision;
            revision = rev(&created);
            assert_eq!(revision, prior_revision + 1, "create revision for {family}");
            assert_crud_contract_v4(&vectors,family,"create",&created);
            contract_v4_pass(&create_command);
            compiled_smoke_pass(&create_command);

            // The first family also proves stale CAS is fail-closed and non-mutating.
            if index == 0 {
                let stale = dispatch_inner(&state, &update_command, obj([
                    ("entityId".to_owned(), s(&entity_id)),
                    ("expectedRevision".to_owned(), n(prior_revision)),
                    ("patch".to_owned(), obj([("name".to_owned(), s("stale"))])),
                    ("profileId".to_owned(), s("smoke-profile")),
                ])).expect_err("stale CAS must be rejected");
                assert!(stale.starts_with("ConflictError:"), "unexpected stale-CAS error: {stale}");
            }

            let updated = call(&state, &update_command, obj([
                ("entityId".to_owned(), s(&entity_id)),
                ("expectedRevision".to_owned(), n(revision)),
                ("patch".to_owned(), obj([("name".to_owned(), s("updated"))])),
                ("profileId".to_owned(), s("smoke-profile")),
            ]));
            revision = rev(&updated);
            assert_crud_contract_v4(&vectors,family,"update",&updated);
            contract_v4_pass(&update_command);
            compiled_smoke_pass(&update_command);

            let deleted = call(&state, &delete_command, obj([
                ("entityId".to_owned(), s(&entity_id)),
                ("expectedRevision".to_owned(), n(revision)),
                ("profileId".to_owned(), s("smoke-profile")),
            ]));
            revision = rev(&deleted);
            assert_crud_contract_v4(&vectors,family,"delete",&deleted);
            contract_v4_pass(&delete_command);
            compiled_smoke_pass(&delete_command);
        }
        assert_eq!(revision, 34, "1 initial revision + 33 CRUD mutations");

        // Exercise the remaining fixed source paths before destructive recovery.
        let loaded = call(&state, "desktop_load_account", obj([]));
        assert!(loaded.get("profiles").and_then(JsonValue::as_array).is_some());
        assert_fixed_contract_v4(&vectors,"desktop_load_account",&loaded);
        contract_v4_pass("desktop_load_account");
        compiled_smoke_pass("desktop_load_account");
        let audit = call(&state, "desktop_audit_references", obj([
            ("profileId".to_owned(), s("smoke-profile")),
        ]));
        assert_eq!(audit.get("valid"), Some(&JsonValue::Bool(true)));
        assert_fixed_contract_v4(&vectors,"desktop_audit_references",&audit);
        contract_v4_pass("desktop_audit_references");
        compiled_smoke_pass("desktop_audit_references");

        let saved = call(&state, "desktop_save_profile", obj([
            ("data".to_owned(), load_profile(&open_database(&state.db_path).unwrap(), "smoke-profile").unwrap()),
            ("expectedRevision".to_owned(), n(revision)),
            ("profileId".to_owned(), s("smoke-profile")),
        ]));
        revision = rev(&saved);
        assert_eq!(revision, 35);
        assert_fixed_contract_v4(&vectors,"desktop_save_profile",&saved);
        contract_v4_pass("desktop_save_profile");
        compiled_smoke_pass("desktop_save_profile");

        let profiles = call(&state, "desktop_save_profiles", obj([
            ("profiles".to_owned(), JsonValue::Array(vec![obj([
                ("id".to_owned(), s("smoke-profile")),
                ("name".to_owned(), s("Rust smoke renamed")),
            ])])),
        ]));
        assert_eq!(profiles.get("saved").and_then(JsonValue::as_u64_exact), Some(1));
        assert_fixed_contract_v4(&vectors,"desktop_save_profiles",&profiles);
        contract_v4_pass("desktop_save_profiles");
        compiled_smoke_pass("desktop_save_profiles");
        let config = call(&state, "desktop_save_config", obj([
            ("config".to_owned(), obj([("theme".to_owned(), s("dark"))])),
        ]));
        assert_eq!(config.get("ok"), Some(&JsonValue::Bool(true)));
        assert_fixed_contract_v4(&vectors,"desktop_save_config",&config);
        contract_v4_pass("desktop_save_config");
        compiled_smoke_pass("desktop_save_config");

        let compound = call(&state, "desktop_apply_compound", obj([
            ("expectedRevision".to_owned(), n(revision)),
            ("kind".to_owned(), s("smoke")),
            ("operations".to_owned(), JsonValue::Array(vec![obj([
                ("action".to_owned(), s("create")),
                ("item".to_owned(), obj([
                    ("id".to_owned(), s("compound-smoke-tag")),
                    ("name".to_owned(), s("Compound smoke")),
                ])),
                ("path".to_owned(), s("tags")),
            ])])),
            ("profileId".to_owned(), s("smoke-profile")),
        ]));
        assert_eq!(compound.get("operationCount").and_then(JsonValue::as_u64_exact), Some(1));
        revision = rev(&compound);
        assert_eq!(revision, 36);
        assert_fixed_contract_v4(&vectors,"desktop_apply_compound",&compound);
        contract_v4_pass("desktop_apply_compound");
        compiled_smoke_pass("desktop_apply_compound");
        let compounds = call(&state, "desktop_list_compound_operations", obj([
            ("profileId".to_owned(), s("smoke-profile")),
        ]));
        assert!(compounds.get("operations").and_then(JsonValue::as_array).is_some());
        assert_fixed_contract_v4(&vectors,"desktop_list_compound_operations",&compounds);
        contract_v4_pass("desktop_list_compound_operations");
        compiled_smoke_pass("desktop_list_compound_operations");

        let backup = call(&state, "desktop_create_backup", obj([("reason".to_owned(), s("rust-smoke"))]));
        let backup_path = backup.get("path").and_then(JsonValue::as_str).expect("backup path");
        assert!(Path::new(backup_path).is_file());
        assert_fixed_contract_v4(&vectors,"desktop_create_backup",&backup);
        contract_v4_pass("desktop_create_backup");
        compiled_smoke_pass("desktop_create_backup");

        let deleted = call(&state, "desktop_delete_profile", obj([
            ("expectedRevision".to_owned(), n(revision)),
            ("profileId".to_owned(), s("smoke-profile")),
            ("reason".to_owned(), s("rust-smoke-delete")),
        ]));
        assert_eq!(deleted.get("deleted"), Some(&JsonValue::Bool(true)));
        assert_fixed_contract_v4(&vectors,"desktop_delete_profile",&deleted);
        contract_v4_pass("desktop_delete_profile");
        compiled_smoke_pass("desktop_delete_profile");
        let tombstones = call(&state, "desktop_list_deleted_profiles", obj([]));
        let tombstone_id = tombstones.get("items")
            .and_then(JsonValue::as_array).and_then(|items| items.first())
            .and_then(|item| item.get("tombstoneId")).and_then(JsonValue::as_str)
            .expect("profile tombstone id").to_owned();
        assert_fixed_contract_v4(&vectors,"desktop_list_deleted_profiles",&tombstones);
        contract_v4_pass("desktop_list_deleted_profiles");
        compiled_smoke_pass("desktop_list_deleted_profiles");
        let restored = call(&state, "desktop_restore_deleted_profile", obj([
            ("tombstoneId".to_owned(), s(tombstone_id)),
        ]));
        assert_eq!(restored.get("ok"), Some(&JsonValue::Bool(true)));
        assert_fixed_contract_v4(&vectors,"desktop_restore_deleted_profile",&restored);
        contract_v4_pass("desktop_restore_deleted_profile");
        compiled_smoke_pass("desktop_restore_deleted_profile");

        let health = call(&state, "desktop_health_check", obj([]));
        assert_eq!(health.get("ok"), Some(&JsonValue::Bool(true)), "health={}", canonical_json(&health));
        assert_fixed_contract_v4(&vectors,"desktop_health_check",&health);
        contract_v4_pass("desktop_health_check");
        compiled_smoke_pass("desktop_health_check");

        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn existing_corrupt_database_is_rejected_before_any_startup_write() {
        let root=test_root("readonly_preflight_corrupt");let _=std::fs::remove_dir_all(&root);std::fs::create_dir_all(&root).expect("test root");
        let db=root.join("borion.sqlite");let original=b"definitely-not-a-sqlite-database".to_vec();std::fs::write(&db,&original).expect("write corrupt fixture");
        let err=initialize_state(db.clone(),root.join("backups"),root.join("profile-delete-backups")).expect_err("corrupt DB must fail startup");
        assert!(err.contains("SQLite")||err.contains("database"),"unexpected preflight error: {err}");
        assert_eq!(std::fs::read(&db).expect("read after failed preflight"),original,"read-only preflight must not rewrite corrupt DB bytes");
        assert!(!PathBuf::from(format!("{}-wal",db.to_string_lossy())).exists(),"failed preflight must not create WAL");
        let _=std::fs::remove_dir_all(&root);
    }

    #[test]
    fn newer_schema_is_rejected_readonly_before_runtime_migration() {
        let root=test_root("readonly_preflight_future");let _=std::fs::remove_dir_all(&root);std::fs::create_dir_all(&root).expect("test root");
        let db=root.join("borion.sqlite");{
            let conn=Connection::open(&db).expect("future fixture open");
            conn.execute_batch("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at INTEGER NOT NULL); INSERT INTO schema_migrations(version,applied_at) VALUES(999,1);").expect("future fixture schema");
        }
        let before=std::fs::read(&db).expect("future fixture bytes");
        let err=initialize_state(db.clone(),root.join("backups"),root.join("profile-delete-backups")).expect_err("future schema must fail startup");
        assert!(err.contains("newer than supported"),"unexpected future-schema error: {err}");
        assert_eq!(std::fs::read(&db).expect("future bytes after preflight"),before,"future schema rejection must be read-only");
        assert!(!PathBuf::from(format!("{}-wal",db.to_string_lossy())).exists(),"future schema preflight must not create WAL");
        let _=std::fs::remove_dir_all(&root);
    }

    #[test]
    fn profile_delete_backup_paths_are_confined_to_host_owned_directory() {
        let root=test_root("backup_path_confinement");let inside=root.join("recover");let outside=root.join("outside");let _=std::fs::remove_dir_all(&root);std::fs::create_dir_all(&inside).expect("inside");std::fs::create_dir_all(&outside).expect("outside");
        let db=root.join("db.sqlite");let state=initialize_state(db,root.join("manual"),inside.clone()).expect("state");
        let good=inside.join("good.borion");let bad=outside.join("bad.borion");std::fs::write(&good,b"x").expect("good");std::fs::write(&bad,b"x").expect("bad");
        assert!(confined_profile_delete_backup(&state,&good).is_ok());
        assert!(confined_profile_delete_backup(&state,&bad).is_err());
        assert!(confined_profile_delete_backup(&state,&inside.join("not-borion.zip")).is_err());
        let _=std::fs::remove_dir_all(&root);
    }

    #[test]
    fn restored_tombstone_is_consumed_before_redelete() {
        let root=test_root("restore_tombstone_consume");let _=std::fs::remove_dir_all(&root);
        let state=initialize_state(root.join("data/borion.sqlite"),root.join("backups"),root.join("delete")).expect("state");
        let created=call(&state,"desktop_create_profile",obj([("profile".to_owned(),obj([("id".to_owned(),s("cycle")),("name".to_owned(),s("Cycle"))]))]));
        let mut revision=rev(&created);
        let _=call(&state,"desktop_delete_profile",obj([("expectedRevision".to_owned(),n(revision)),("profileId".to_owned(),s("cycle"))]));
        let first=call(&state,"desktop_list_deleted_profiles",obj([]));
        let first_tid=first.get("items").and_then(JsonValue::as_array).and_then(|x|x.first()).and_then(|x|x.get("tombstoneId")).and_then(JsonValue::as_str).expect("first tombstone").to_owned();
        let restored=call(&state,"desktop_restore_deleted_profile",obj([("tombstoneId".to_owned(),s(&first_tid))]));
        assert_eq!(restored.get("tombstoneConsumed"),Some(&JsonValue::Bool(true)));
        revision=rev(&restored);
        let mut data=load_profile(&open_database(&state.db_path).unwrap(),"cycle").unwrap();data.as_object_mut().unwrap().insert("marker".to_owned(),s("newer"));
        let saved=call(&state,"desktop_save_profile",obj([("data".to_owned(),data),("expectedRevision".to_owned(),n(revision)),("profileId".to_owned(),s("cycle"))]));revision=rev(&saved);
        let _=call(&state,"desktop_delete_profile",obj([("expectedRevision".to_owned(),n(revision)),("profileId".to_owned(),s("cycle"))]));
        let second=call(&state,"desktop_list_deleted_profiles",obj([]));let items=second.get("items").and_then(JsonValue::as_array).expect("items");
        assert_eq!(items.len(),1,"consumed older tombstone must not reappear after a later delete");
        assert_ne!(items[0].get("tombstoneId").and_then(JsonValue::as_str),Some(first_tid.as_str()));
        let _=std::fs::remove_dir_all(root);
    }

}
