use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, OpenOptions};
use std::path::{Path, PathBuf};

use borion_native_core_contract::{canonical_json, parse_json_bytes, sha256_hex, JsonValue, SCHEMA_VERSION};
use borion_native_core_contract::archive::{extract_store_member, inspect_store_zip, read_store_member, sha256_file, write_store_zip, StoreZipItem, StoreZipSource};
use rusqlite::{Connection, OpenFlags, OptionalExtension, params};

fn integrity(m:impl Into<String>)->String{format!("IntegrityError: {}",m.into())}
fn ioerr(m:impl Into<String>)->String{format!("IntegrityError: archive I/O: {}",m.into())}
fn s(v:impl Into<String>)->JsonValue{JsonValue::String(v.into())}
fn n(v:u64)->JsonValue{JsonValue::Number(v.to_string())}
fn obj(e:impl IntoIterator<Item=(String,JsonValue)>)->JsonValue{JsonValue::Object(e.into_iter().collect())}
fn archive_err(e:borion_native_core_contract::archive::ArchiveError)->String{ioerr(format!("{e:?}"))}


struct PublishReservation(PathBuf);
impl Drop for PublishReservation { fn drop(&mut self){let _=fs::remove_file(&self.0);} }

fn publish_lock_path(destination:&Path)->PathBuf{PathBuf::from(format!("{}.publish-lock",destination.to_string_lossy()))}

fn reserve_publish_destination(destination:&Path)->Result<PublishReservation,String>{
    let lock=publish_lock_path(destination);
    OpenOptions::new().write(true).create_new(true).open(&lock).map_err(|e|integrity(format!("Backup publish reservation failed: {e}")))?;
    Ok(PublishReservation(lock))
}

fn publish_validated_backup(tmp:&Path,destination:&Path,nonce:u64)->Result<JsonValue,String>{
    let _reservation=reserve_publish_destination(destination)?;
    if destination.exists(){return Err(integrity("Backup destination appeared during publish; refusing overwrite"));}
    fs::rename(tmp,destination).map_err(|e|ioerr(format!("Atomic backup publish failed: {e}")))?;
    match validate_backup(destination,nonce){
        Ok(manifest)=>Ok(manifest),
        Err(error)=>{let _=fs::remove_file(destination);Err(integrity(format!("Published backup failed final-path verification: {error}")))}
    }
}

fn snapshot_counts(path:&Path,require_derived:bool)->Result<(u64,u64,u64,BTreeMap<String,JsonValue>),String>{
    let c=Connection::open_with_flags(path,OpenFlags::SQLITE_OPEN_READ_ONLY).map_err(|e|integrity(format!("Cannot open backup snapshot read-only: {e}")))?;
    c.execute_batch("PRAGMA foreign_keys=ON;").map_err(|e|integrity(e.to_string()))?;
    let check:String=c.query_row("PRAGMA integrity_check",[],|r|r.get(0)).map_err(|e|integrity(e.to_string()))?;
    if check!="ok"{return Err(integrity("Snapshot integrity_check failed"));}
    let mut fk_stmt=c.prepare("PRAGMA foreign_key_check").map_err(|e|integrity(e.to_string()))?;
    let mut fk_rows=fk_stmt.query([]).map_err(|e|integrity(e.to_string()))?;
    if fk_rows.next().map_err(|e|integrity(e.to_string()))?.is_some(){return Err(integrity("Snapshot foreign_key_check failed"));}
    drop(fk_rows);drop(fk_stmt);
    let schema:i64=c.query_row("SELECT COALESCE(MAX(version),0) FROM schema_migrations",[],|r|r.get(0)).map_err(|e|integrity(e.to_string()))?;
    if schema!=SCHEMA_VERSION as i64{return Err(integrity(format!("Snapshot schema mismatch: {schema}")));}
    let profiles:i64=c.query_row("SELECT COUNT(*) FROM profiles",[],|r|r.get(0)).map_err(|e|integrity(e.to_string()))?;
    let tx:i64=c.query_row("SELECT COUNT(*) FROM transactions",[],|r|r.get(0)).map_err(|e|integrity(e.to_string()))?;
    let norm:i64=c.query_row("SELECT COUNT(*) FROM normalized_entities",[],|r|r.get(0)).map_err(|e|integrity(e.to_string()))?;
    let mut by=BTreeMap::new();
    let mut st=c.prepare("SELECT collection_path,COUNT(*) FROM normalized_entities GROUP BY collection_path ORDER BY collection_path").map_err(|e|integrity(e.to_string()))?;
    let rows=st.query_map([],|r|Ok((r.get::<_,String>(0)?,r.get::<_,i64>(1)?))).map_err(|e|integrity(e.to_string()))?;
    for row in rows{let(k,v)=row.map_err(|e|integrity(e.to_string()))?;by.insert(k,n(u64::try_from(v).map_err(|_|integrity("Negative snapshot collection count"))?));}
    drop(st);
    let mut payload_stmt=c.prepare("SELECT profile_id,raw_json,sha256 FROM profile_payloads ORDER BY profile_id").map_err(|e|integrity(e.to_string()))?;
    let payload_rows=payload_stmt.query_map([],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get::<_,String>(2)?))).map_err(|e|integrity(e.to_string()))?;
    let mut payload_ids=BTreeSet::new();
    for row in payload_rows{
        let(pid,raw,expected)=row.map_err(|e|integrity(e.to_string()))?;payload_ids.insert(pid.clone());
        if sha256_hex(raw.as_bytes())!=expected{return Err(integrity(format!("Snapshot profile hash mismatch: {pid}")));}
        let parsed=parse_json_bytes(raw.as_bytes()).map_err(|e|integrity(format!("Snapshot profile JSON invalid: {e:?}")))?;
        if parsed.as_object().is_none()||canonical_json(&parsed)!=raw{return Err(integrity(format!("Snapshot profile JSON noncanonical: {pid}")));}
    }
    drop(payload_stmt);
    let mut profile_stmt=c.prepare("SELECT id FROM profiles").map_err(|e|integrity(e.to_string()))?;
    let profile_rows=profile_stmt.query_map([],|r|r.get::<_,String>(0)).map_err(|e|integrity(e.to_string()))?;
    let mut profile_ids=BTreeSet::new();for row in profile_rows{profile_ids.insert(row.map_err(|e|integrity(e.to_string()))?);}drop(profile_stmt);
    if profile_ids!=payload_ids{return Err(integrity("Snapshot profile/payload sets do not match"));}
    if require_derived{
        let report=crate::runtime::assert_derived_indexes_intact(&c,false)?;
        let tracked=report.get("trackedCount").and_then(JsonValue::as_u64_exact).unwrap_or(0);
        let count=report.get("profileCount").and_then(JsonValue::as_u64_exact).unwrap_or(0);
        if tracked!=count{return Err(integrity("Snapshot is missing derived index fingerprints"));}
    }
    Ok((u64::try_from(profiles).map_err(|_|integrity("Negative profile count"))?,u64::try_from(tx).map_err(|_|integrity("Negative transaction count"))?,u64::try_from(norm).map_err(|_|integrity("Negative normalized count"))?,by))
}

fn make_snapshot(conn:&Connection,destination:&Path)->Result<(),String>{
    if destination.exists(){return Err(integrity("Snapshot destination already exists"));}
    let p=destination.to_string_lossy().to_string();conn.execute("VACUUM INTO ?1",params![p]).map_err(|e|integrity(format!("SQLite VACUUM INTO failed: {e}")))?;Ok(())
}

pub fn create_backup(conn:&Connection,destination:&Path,backup_type:&str,created_at:u64)->Result<JsonValue,String>{
    let derived=crate::runtime::assert_derived_indexes_intact(conn,true)?;
    let tracked=derived.get("trackedCount").and_then(JsonValue::as_u64_exact).unwrap_or(0);
    let count=derived.get("profileCount").and_then(JsonValue::as_u64_exact).unwrap_or(0);
    if tracked!=count{return Err(integrity("Backup requires every derived index to be fingerprinted"));}
    if let Some(parent)=destination.parent(){fs::create_dir_all(parent).map_err(|e|ioerr(e.to_string()))?;}
    if destination.exists(){return Err(integrity("Backup destination already exists"));}
    let snapshot=destination.with_extension(format!("sqlite-snapshot-{created_at}"));let tmp=destination.with_extension(format!("borion-tmp-{created_at}"));
    if snapshot.exists()||tmp.exists(){return Err(integrity("Backup temporary destination collision"));}
    let result=(||{
        make_snapshot(conn,&snapshot)?;let(size,db_sha)=sha256_file(&snapshot).map_err(archive_err)?;let(profiles,tx,norm,by)=snapshot_counts(&snapshot,true)?;
        let manifest=obj([
            ("backupType".to_owned(),s(backup_type)),("createdAt".to_owned(),n(created_at)),
            ("database".to_owned(),obj([("path".to_owned(),s("database/borion.sqlite")),("sha256".to_owned(),s(&db_sha)),("size".to_owned(),n(size))])),
            ("format".to_owned(),s("borion-desktop-backup")),("formatVersion".to_owned(),n(1)),("integrityPolicyVersion".to_owned(),n(2)),("profileCount".to_owned(),n(profiles)),
            ("recordCounts".to_owned(),obj([("byCollection".to_owned(),JsonValue::Object(by)),("normalizedEntities".to_owned(),n(norm)),("transactions".to_owned(),n(tx))])),
            ("schemaVersion".to_owned(),n(SCHEMA_VERSION as u64)),
        ]);
        let manifest_bytes=(canonical_json(&manifest)+"\n").into_bytes();let hashes=obj([("database/borion.sqlite".to_owned(),s(&db_sha)),("manifest.json".to_owned(),s(sha256_hex(&manifest_bytes)))]);let hashes_bytes=(canonical_json(&hashes)+"\n").into_bytes();
        write_store_zip(&tmp,&[StoreZipItem{name:"manifest.json",source:StoreZipSource::Bytes(&manifest_bytes)},StoreZipItem{name:"database/borion.sqlite",source:StoreZipSource::File(&snapshot)},StoreZipItem{name:"integrity/hashes.json",source:StoreZipSource::Bytes(&hashes_bytes)}]).map_err(archive_err)?;
        let _=validate_backup(&tmp,created_at)?;
        publish_validated_backup(&tmp,destination,created_at.wrapping_add(1))
    })();let _=fs::remove_file(&snapshot);if result.is_err(){let _=fs::remove_file(&tmp);}result
}

pub fn validate_backup(path:&Path,nonce:u64)->Result<JsonValue,String>{
    let entries=inspect_store_zip(path).map_err(archive_err)?;let names: BTreeSet<_>=entries.iter().map(|e|e.name.as_str()).collect();let expected:BTreeSet<_>=["manifest.json","database/borion.sqlite","integrity/hashes.json"].into_iter().collect();if names!=expected{return Err(integrity("Unexpected or missing .borion members"));}
    let manifest_raw=read_store_member(path,"manifest.json",1024*1024).map_err(archive_err)?;let hashes_raw=read_store_member(path,"integrity/hashes.json",1024*1024).map_err(archive_err)?;let manifest=parse_json_bytes(&manifest_raw).map_err(|e|integrity(format!("Invalid backup manifest: {e:?}")))?;let hashes=parse_json_bytes(&hashes_raw).map_err(|e|integrity(format!("Invalid backup hashes: {e:?}")))?;
    if canonical_json(&manifest)+"\n"!=String::from_utf8(manifest_raw.clone()).map_err(|_|integrity("Manifest not UTF-8"))?{return Err(integrity("Backup manifest is not canonical JSON"));}if canonical_json(&hashes)+"\n"!=String::from_utf8(hashes_raw.clone()).map_err(|_|integrity("Hashes not UTF-8"))?{return Err(integrity("Backup hashes are not canonical JSON"));}
    if manifest.get("format").and_then(JsonValue::as_str)!=Some("borion-desktop-backup")||manifest.get("formatVersion").and_then(JsonValue::as_u64_exact)!=Some(1){return Err(integrity("Unsupported .borion format"));}let db_manifest=manifest.get("database").and_then(JsonValue::as_object).ok_or_else(||integrity("Missing database manifest"))?;if db_manifest.get("path").and_then(JsonValue::as_str)!=Some("database/borion.sqlite"){return Err(integrity("Unsupported .borion database member path"));}if manifest.get("integrityPolicyVersion").and_then(JsonValue::as_u64_exact)!=Some(2){return Err(integrity("Backup does not meet derived-index integrity policy v2"));}let schema=manifest.get("schemaVersion").and_then(JsonValue::as_u64_exact).ok_or_else(||integrity("Missing backup schema"))?;if schema>SCHEMA_VERSION as u64{return Err(integrity("Backup schema is newer than runtime"));}
    if hashes.get("manifest.json").and_then(JsonValue::as_str)!=Some(sha256_hex(&manifest_raw).as_str()){return Err(integrity("Manifest hash mismatch"));}
    let extracted=path.with_extension(format!("verify-{nonce}.sqlite"));if extracted.exists(){return Err(integrity("Backup verification temporary collision"));}let(size,sha)=extract_store_member(path,"database/borion.sqlite",&extracted).map_err(archive_err)?;let verify=(||{if hashes.get("database/borion.sqlite").and_then(JsonValue::as_str)!=Some(sha.as_str()){return Err(integrity("Database hash mismatch"));}let db=db_manifest;if db.get("sha256").and_then(JsonValue::as_str)!=Some(sha.as_str())||db.get("size").and_then(JsonValue::as_u64_exact)!=Some(size){return Err(integrity("Manifest database hash/size mismatch"));}let(profiles,tx,norm,by)=snapshot_counts(&extracted,true)?;if manifest.get("profileCount").and_then(JsonValue::as_u64_exact)!=Some(profiles){return Err(integrity("Backup profileCount mismatch"));}let rc=manifest.get("recordCounts").and_then(JsonValue::as_object).ok_or_else(||integrity("Missing recordCounts"))?;if rc.get("transactions").and_then(JsonValue::as_u64_exact)!=Some(tx)||rc.get("normalizedEntities").and_then(JsonValue::as_u64_exact)!=Some(norm)||rc.get("byCollection").and_then(JsonValue::as_object)!=Some(&by){return Err(integrity("Backup record counts mismatch"));}Ok(manifest.clone())})();let _=fs::remove_file(&extracted);verify
}

pub fn extract_verified_database(path:&Path,destination:&Path,nonce:u64)->Result<(JsonValue,u64,String),String>{
    let manifest=validate_backup(path,nonce)?;
    if destination.exists(){return Err(integrity("Restore destination already exists"));}
    let db=manifest.get("database").and_then(JsonValue::as_object).ok_or_else(||integrity("Missing database manifest"))?;
    let expected_size=db.get("size").and_then(JsonValue::as_u64_exact).ok_or_else(||integrity("Missing database size"))?;
    let expected_sha=db.get("sha256").and_then(JsonValue::as_str).ok_or_else(||integrity("Missing database hash"))?.to_owned();
    let extracted=extract_store_member(path,"database/borion.sqlite",destination).map_err(archive_err);
    let (size,sha)=match extracted{Ok(value)=>value,Err(error)=>{let _=fs::remove_file(destination);return Err(error);}};
    if size!=expected_size||sha!=expected_sha{let _=fs::remove_file(destination);return Err(integrity("Backup changed between validation and restore extraction"));}
    Ok((manifest,size,sha))
}

pub fn sanitize_backup_type(raw:&str)->String{
    let safe:String=raw.chars().map(|c|if c.is_alphanumeric()||c=='-'||c=='_'{c}else{'-'}).take(40).collect();
    if safe.is_empty(){"manual".to_owned()}else{safe}
}

pub fn backup_path_for(directory:&Path,prefix:&str,nonce:u64)->PathBuf{let safe:String=prefix.chars().map(|c|if c.is_ascii_alphanumeric()||c=='-'||c=='_'{c}else{'-'}).take(80).collect();directory.join(format!("{}-{}.borion",if safe.is_empty(){"backup"}else{&safe},nonce))}

pub fn rotate_managed_backups(directory:&Path,nonce:u64)->JsonValue{
    let mut policy=BTreeMap::<String,u64>::new();for(k,v)in[("daily",14),("weekly",8),("monthly",24),("pre-update",5),("pre-import",5),("pre-migration",5),("pre-restore",5),("pre-profile-delete",5)]{policy.insert(k.to_owned(),v);}
    let mut groups:BTreeMap<String,Vec<(PathBuf,u64)>>=BTreeMap::new();let mut invalid=Vec::new();
    if let Ok(rd)=fs::read_dir(directory){for entry in rd.flatten(){let p=entry.path();if p.extension().and_then(|x|x.to_str())!=Some("borion"){continue}match validate_backup(&p,nonce.wrapping_add(groups.len() as u64+1)){Ok(m)=>{let typ=m.get("backupType").and_then(JsonValue::as_str).unwrap_or("unknown").to_owned();let at=m.get("createdAt").and_then(JsonValue::as_u64_exact).unwrap_or(0);groups.entry(typ).or_default().push((p,at));},Err(e)=>invalid.push(obj([("error".to_owned(),s(e)),("path".to_owned(),s(p.to_string_lossy().into_owned()))]))}}}
    let mut kept=Vec::new();let mut deleted=Vec::new();for(typ,mut items)in groups{items.sort_by(|a,b|(b.1,b.0.file_name()).cmp(&(a.1,a.0.file_name())));let limit=policy.get(&typ).copied().unwrap_or(u64::MAX);for(index,(p,_))in items.into_iter().enumerate(){if(index as u64)<limit{kept.push(s(p.to_string_lossy().into_owned()));}else if fs::remove_file(&p).is_ok(){deleted.push(s(p.to_string_lossy().into_owned()));}else{kept.push(s(p.to_string_lossy().into_owned()));}}}
    kept.sort_by(|a,b|a.as_str().cmp(&b.as_str()));deleted.sort_by(|a,b|a.as_str().cmp(&b.as_str()));let policy_json=JsonValue::Object(policy.into_iter().map(|(k,v)|(k,n(v))).collect());obj([("deleted".to_owned(),JsonValue::Array(deleted)),("invalidPreserved".to_owned(),JsonValue::Array(invalid)),("kept".to_owned(),JsonValue::Array(kept)),("policy".to_owned(),policy_json)])
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn backup_type_sanitization_matches_managed_backup_policy(){
        assert_eq!(sanitize_backup_type("manual"),"manual");
        assert_eq!(sanitize_backup_type("pre update / unsafe"),"pre-update---unsafe");
        assert_eq!(sanitize_backup_type(""),"manual");
        assert_eq!(sanitize_backup_type(&"x".repeat(80)),"x".repeat(40));
    }

    #[test]
    fn publish_reservation_is_exclusive_and_cleanup_is_raii(){
        let root=std::env::temp_dir().join(format!("borion_publish_reservation_{}",std::process::id()));let _=fs::remove_dir_all(&root);fs::create_dir_all(&root).expect("test root");
        let destination=root.join("backup.borion");let first=reserve_publish_destination(&destination).expect("first reservation");
        assert!(reserve_publish_destination(&destination).is_err(),"second publisher must fail while reservation exists");
        drop(first);assert!(!publish_lock_path(&destination).exists(),"reservation lock must be removed on normal unwind");
        let second=reserve_publish_destination(&destination).expect("reservation after cleanup");drop(second);let _=fs::remove_dir_all(&root);
    }
}
