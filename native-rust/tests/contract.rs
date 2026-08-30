use borion_native_core_contract::*;

#[test]
fn frozen_surface_counts() {
    assert_eq!(CONTRACT_VERSION, 4);
    assert_eq!(SCHEMA_VERSION, 6);
    assert_eq!(FIXED_COMMANDS.len(), 13);
    assert_eq!(ENTITY_FAMILIES.len(), 11);
    assert_eq!(SYNCABLE_COLLECTION_PATHS.len(), 29);
}

#[test]
fn money_vectors_match_contract_v4() {
    let cases: &[(&str, i64)] = &[
        ("0", 0i64),
        ("0.0049", 0i64),
        ("0.005", 1i64),
        ("1.005", 101i64),
        ("2.675", 268i64),
        ("10.115", 1012i64),
        ("123.45", 12345i64),
        ("-1.005", -101i64),
        ("-10.115", -1012i64),
    ];
    for (input, expected) in cases {
        assert_eq!(money_to_cents(input), Ok(*expected), "input={input}");
    }
    for invalid in ["NaN", "Infinity", "-Infinity", "not-a-number", ""] {
        assert!(money_to_cents(invalid).is_err(), "invalid={invalid}");
    }
}

#[test]
fn wal_vectors_match_contract_v4() {
    let cases: &[(&[u8], WalByteOrder, (u32,u32), (u32,u32))] = &[
        (&[0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00], WalByteOrder::Little, (0u32, 0u32), (0u32, 0u32)),
        (&[0x01, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00], WalByteOrder::Little, (0u32, 0u32), (1u32, 3u32)),
        (&[0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x02], WalByteOrder::Big, (0u32, 0u32), (1u32, 3u32)),
        (&[0x78, 0x56, 0x34, 0x12, 0xf0, 0xde, 0xbc, 0x9a, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88], WalByteOrder::Little, (270544960u32, 1348497536u32), (347758577u32, 4211346670u32)),
        (&[0x12, 0x34, 0x56, 0x78, 0x9a, 0xbc, 0xde, 0xf0, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08], WalByteOrder::Big, (16909060u32, 84281096u32), (3510479364u32, 2386753416u32)),
    ];
    for (data, order, seed, expected) in cases {
        assert_eq!(wal_checksum(data, *order, *seed), Ok(*expected));
    }
    assert_eq!(wal_checksum(&[0u8; 7], WalByteOrder::Little, (0,0)), Err(ContractError::WalAlignment));
}

#[test]
fn host_path_collision_primitive_is_case_and_separator_safe() {
    let protected = ["C:/Borion/borion.sqlite", "C:/Borion/borion.sqlite-wal", "C:/Borion/borion.sqlite-shm"];
    assert!(destination_collides("c:\\borion\\BORION.SQLITE", &protected));
    assert!(destination_collides("C:/Borion/borion.sqlite-wal", &protected));
    assert!(!destination_collides("C:/Borion/Backups/manual.borion", &protected));
}
#[test]
fn money_round_half_up_accepts_decimal_exponents_without_binary_float_drift() {
    assert_eq!(money_to_cents("1e-2"), Ok(1));
    assert_eq!(money_to_cents("5e-3"), Ok(1));
    assert_eq!(money_to_cents("4.999e-3"), Ok(0));
    assert_eq!(money_to_cents("-5e-3"), Ok(-1));
    assert_eq!(money_to_cents("1.234e2"), Ok(12340));
    assert_eq!(money_to_cents("0.000001"), Ok(0));
}


#[test]
fn sha256_known_vectors() {
    assert_eq!(sha256_hex(b""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    assert_eq!(sha256_hex(b"abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
}

#[test]
fn strict_json_rejects_duplicate_nonfinite_surrogate_depth_and_utf8() {
    use borion_native_core_contract::json::*;
    assert!(matches!(parse_json(r#"{"a":1,"a":2}"#), Err(JsonError::DuplicateKey(_))));
    assert!(parse_json(r#"{"x":1e10000}"#).is_err());
    assert!(parse_json(r#"{"x":"\ud800"}"#).is_err());
    assert!(parse_json_bytes(b"{\"x\":\"\xff\"}").is_err());
    let deep = format!("{}0{}", "[".repeat(140), "]".repeat(140));
    assert!(matches!(parse_json(&deep), Err(JsonError::MaximumDepthExceeded)));
}

#[test]
fn strict_json_canonicalizes_key_order_without_ascii_escaping_unicode() {
    let parsed=parse_json(r#"{"z":1,"a":"São Paulo — café","m":{"b":1,"a":2}}"#).unwrap();
    assert_eq!(canonical_json(&parsed), r#"{"a":"São Paulo — café","m":{"a":2,"b":1},"z":1}"#);
}

#[test]
fn entity_crud_is_shared_across_all_families_and_delete_records_tombstone() {
    use borion_native_core_contract::domain::*;
    let mut root=parse_json("{}").unwrap();
    for (family,path) in ENTITY_FAMILIES {
        let item=parse_json(&format!(r#"{{"id":"{family}-1","name":"x"}}"#)).unwrap();
        let created=apply_entity_mutation(&mut root,family,"create",None,Some(&item),None,"generated",1).unwrap();
        assert!(created.changed);
        let patch=parse_json(r#"{"name":"y"}"#).unwrap();
        let updated=apply_entity_mutation(&mut root,family,"update",Some(&format!("{family}-1")),None,Some(&patch),"generated",2).unwrap();
        assert_eq!(updated.entity.unwrap().get("name").unwrap().as_str(),Some("y"));
        let deleted=apply_entity_mutation(&mut root,family,"delete",Some(&format!("{family}-1")),None,None,"generated",3).unwrap();
        assert!(deleted.deleted, "family={family} path={path}");
        let missing=apply_entity_mutation(&mut root,family,"delete",Some(&format!("{family}-1")),None,None,"generated",4).unwrap();
        assert!(!missing.changed);
    }
}

#[test]
fn data_guard_blocks_zeroing_critical_collection_without_new_tombstones() {
    use borion_native_core_contract::domain::*;
    let before=parse_json(r#"{"cheques":{"items":[{"id":"c1"},{"id":"c2"}]}}"#).unwrap();
    let after=parse_json(r#"{"cheques":{"items":[]}}"#).unwrap();
    let reasons=detect_suspicious_profile_drop(&before,&after);
    assert_eq!(reasons.len(),1);
    assert!(!suspicious_drop_covered_by_new_tombstones(&before,&after,&reasons));
}

#[test]
fn reference_audit_detects_missing_transaction_account() {
    use borion_native_core_contract::domain::*;
    let data=parse_json(r#"{"contas":[{"id":"a1"}],"transacoes":[{"id":"t1","accountId":"missing"}]}"#).unwrap();
    let issues=build_reference_issues(&data).unwrap();
    assert!(issues.iter().any(|x|x.kind=="transacao_sem_conta"&&x.ref_id=="missing"));
}

#[test]
fn sha256_streaming_chunks_match_known_vector() {
    let mut state=Sha256State::new();
    state.update(b"a"); state.update(b"b"); state.update(b"c");
    assert_eq!(state.finalize_hex(), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
}

#[test]
fn zip_store_round_trip_and_crc_guard() {
    use borion_native_core_contract::archive::*;
    use std::fs;
    let root=std::env::temp_dir().join(format!("borion_zip_store_{}",std::process::id())); let _=fs::remove_dir_all(&root);fs::create_dir_all(&root).unwrap();
    let path=root.join("test.borion"); let a=b"{}\n"; let b=b"sqlite-bytes";
    write_store_zip(&path,&[StoreZipItem{name:"manifest.json",source:StoreZipSource::Bytes(a)},StoreZipItem{name:"database/borion.sqlite",source:StoreZipSource::Bytes(b)}]).unwrap();
    let entries=inspect_store_zip(&path).unwrap(); assert_eq!(entries.len(),2); assert_eq!(read_store_member(&path,"manifest.json",1024).unwrap(),a);
    let out=root.join("db");let(size,hash)=extract_store_member(&path,"database/borion.sqlite",&out).unwrap();assert_eq!(size,b.len() as u64);assert_eq!(hash,sha256_hex(b));
    let _=fs::remove_dir_all(&root);
}

#[test]
fn canonical_float_rendering_matches_cpython_json_contract_vectors() {
    let parsed=parse_json(r#"{"fraction":0.125,"negzero":-0.0,"tiny":0.000001,"wholeFloat":10.0,"exp":1e20,"expInput":1e2}"#).unwrap();
    assert_eq!(canonical_json(&parsed), r#"{"exp":1e+20,"expInput":100.0,"fraction":0.125,"negzero":-0.0,"tiny":1e-06,"wholeFloat":10.0}"#);
}

#[test]
fn targeted_mutation_rejects_ambiguous_legacy_entity_ids() {
    use borion_native_core_contract::domain::*;
    let mut root=parse_json(r#"{"contas":[{"id":"dup","name":"a"},{"id":"dup","name":"b"}]}"#).unwrap();
    let patch=parse_json(r#"{"name":"changed"}"#).unwrap();
    assert!(matches!(apply_entity_mutation(&mut root,"account","update",Some("dup"),None,Some(&patch),"generated",1),Err(DomainError::AmbiguousEntityId(_))));
    assert!(matches!(apply_entity_mutation(&mut root,"account","delete",Some("dup"),None,None,"generated",2),Err(DomainError::AmbiguousEntityId(_))));
    assert_eq!(array_at(&root,&["contas"]).unwrap().len(),2);
}

#[test]
fn zip_store_rejects_trailing_bytes_and_central_directory_tamper() {
    use borion_native_core_contract::archive::*;
    use std::fs;
    use std::io::Write;
    let root=std::env::temp_dir().join(format!("borion_zip_central_{}",std::process::id()));
    let _=fs::remove_dir_all(&root);fs::create_dir_all(&root).unwrap();
    let clean=root.join("clean.borion");
    write_store_zip(&clean,&[StoreZipItem{name:"manifest.json",source:StoreZipSource::Bytes(b"{}\n")}]).unwrap();
    assert_eq!(inspect_store_zip(&clean).unwrap().len(),1);

    let trailing=root.join("trailing.borion");fs::copy(&clean,&trailing).unwrap();
    fs::OpenOptions::new().append(true).open(&trailing).unwrap().write_all(b"JUNK").unwrap();
    assert!(inspect_store_zip(&trailing).is_err());

    let central=root.join("central.borion");fs::copy(&clean,&central).unwrap();
    let mut bytes=fs::read(&central).unwrap();
    let sig=[0x50,0x4b,0x01,0x02];
    let pos=bytes.windows(4).position(|w|w==sig).expect("central signature");
    bytes[pos+16]^=0x01; // CRC32 in central directory; local data/header remain untouched.
    fs::write(&central,&bytes).unwrap();
    assert!(inspect_store_zip(&central).is_err());
    let _=fs::remove_dir_all(&root);
}

#[test]
fn zip_store_writer_rejects_traversal_and_casefold_duplicates() {
    use borion_native_core_contract::archive::*;
    use std::fs;
    let root=std::env::temp_dir().join(format!("borion_zip_names_{}",std::process::id()));
    let _=fs::remove_dir_all(&root);fs::create_dir_all(&root).unwrap();
    assert!(write_store_zip(&root.join("traversal.borion"),&[StoreZipItem{name:"../database/borion.sqlite",source:StoreZipSource::Bytes(b"x")}]).is_err());
    assert!(write_store_zip(&root.join("dup.borion"),&[
        StoreZipItem{name:"manifest.json",source:StoreZipSource::Bytes(b"a")},
        StoreZipItem{name:"MANIFEST.JSON",source:StoreZipSource::Bytes(b"b")},
    ]).is_err());
    let _=fs::remove_dir_all(&root);
}

#[test]
fn zip_store_rejects_unparsed_bytes_inside_central_directory() {
    use borion_native_core_contract::archive::*;
    use std::fs;
    let root=std::env::temp_dir().join(format!("borion_zip_central_padding_{}",std::process::id()));
    let _=fs::remove_dir_all(&root);fs::create_dir_all(&root).unwrap();
    let clean=root.join("clean.borion");
    write_store_zip(&clean,&[StoreZipItem{name:"manifest.json",source:StoreZipSource::Bytes(b"{}\n")}]).unwrap();
    let mut bytes=fs::read(&clean).unwrap();
    let eocd_sig=[0x50,0x4b,0x05,0x06];
    let eocd=bytes.windows(4).rposition(|w|w==eocd_sig).expect("EOCD");
    let old_size=u32::from_le_bytes(bytes[eocd+12..eocd+16].try_into().unwrap());
    bytes.splice(eocd..eocd,[0x13,0x37,0x42]);
    let new_eocd=eocd+3;
    bytes[new_eocd+12..new_eocd+16].copy_from_slice(&(old_size+3).to_le_bytes());
    let padded=root.join("padded.borion");fs::write(&padded,&bytes).unwrap();
    assert!(inspect_store_zip(&padded).is_err());
    let _=fs::remove_dir_all(&root);
}
