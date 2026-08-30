//! Dependency-free Borion domain primitives shared by the future Tauri/SQLite host.
//! The functions here deliberately operate on the strict `JsonValue` tree so that
//! WebView input never gets direct SQL/filesystem authority.

use std::collections::{BTreeMap, BTreeSet};
use crate::json::{JsonValue, object, string, number_u64};

pub const MAX_SAFE_JSON_INTEGER: u64 = 9_007_199_254_740_991;
pub const COMPOUND_OPERATION_LIMIT: usize = 256;
pub const CARTEIRA_CONTA_ID: &str = "carteira-fixa";

pub const CRITICAL_DATA_GUARD_PATHS: &[&[&str]] = &[
    &["transacoes"], &["fixas"], &["fixaPagamentos"], &["liquidez"], &["bens"],
    &["contas"], &["cartoes"], &["boletos"], &["transferencias"], &["agenda"],
    &["metas"], &["assinaturas"], &["investimentos","emCaixa"],
    &["investimentos","ativos"], &["cheques","items"],
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DomainError {
    ExpectedObject(&'static str),
    ExpectedArray(String),
    MissingString(&'static str),
    StringTooLong(&'static str),
    InvalidRevision,
    UnsupportedFamily(String),
    UnsupportedAction(String),
    UnsupportedCollection(String),
    EntityIdRequired,
    EntityAlreadyExists(String),
    EntityNotFound(String),
    AmbiguousEntityId(String),
    InvalidPatch,
    InvalidCompound,
}

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub struct ReferenceIssue {
    pub kind: String,
    pub severity: String,
    pub source_collection: String,
    pub source_id: String,
    pub field: String,
    pub ref_collection: String,
    pub ref_id: String,
    pub legacy_rule: bool,
}

impl ReferenceIssue {
    pub fn signature(&self) -> (String,String,String,String,String,String) {
        (self.kind.clone(),self.source_collection.clone(),self.source_id.clone(),self.field.clone(),self.ref_collection.clone(),self.ref_id.clone())
    }
    pub fn to_json(&self) -> JsonValue {
        object([
            ("field".to_owned(), string(&self.field)),
            ("kind".to_owned(), string(&self.kind)),
            ("legacyRule".to_owned(), JsonValue::Bool(self.legacy_rule)),
            ("refCollection".to_owned(), string(&self.ref_collection)),
            ("refId".to_owned(), string(&self.ref_id)),
            ("severity".to_owned(), string(&self.severity)),
            ("sourceCollection".to_owned(), string(&self.source_collection)),
            ("sourceId".to_owned(), string(&self.source_id)),
        ])
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DropReason {
    pub key: String,
    pub before: usize,
    pub after: usize,
    pub kind: &'static str,
}

impl DropReason {
    pub fn to_json(&self) -> JsonValue {
        object([
            ("after".to_owned(), number_u64(self.after as u64)),
            ("before".to_owned(), number_u64(self.before as u64)),
            ("key".to_owned(), string(&self.key)),
            ("kind".to_owned(), string(self.kind)),
        ])
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct MutationOutcome {
    pub changed: bool,
    pub deleted: bool,
    pub entity: Option<JsonValue>,
    pub entity_id: String,
}

pub fn entity_path(family: &str) -> Option<&'static [&'static str]> {
    Some(match family {
        "account" => &["contas"],
        "boleto" => &["boletos"],
        "card" => &["cartoes"],
        "check" => &["cheques","items"],
        "fixed_expense" => &["fixas"],
        "goal" => &["metas"],
        "reserve_box" => &["reservas","boxes"],
        "reserve_move" => &["reservas","moves"],
        "subscription" => &["assinaturas"],
        "transaction" => &["transacoes"],
        "transfer" => &["transferencias"],
        _ => return None,
    })
}

pub fn collection_key(path: &[&str]) -> String { path.join(".") }

pub fn path_get<'a>(root: &'a JsonValue, path: &[&str]) -> Option<&'a JsonValue> {
    let mut cur = root;
    for part in path { cur = cur.as_object()?.get(*part)?; }
    Some(cur)
}

pub fn array_at<'a>(root: &'a JsonValue, path: &[&str]) -> Option<&'a [JsonValue]> {
    path_get(root, path)?.as_array()
}

pub fn array_at_mut_create<'a>(root: &'a mut JsonValue, path: &[&str]) -> Result<&'a mut Vec<JsonValue>, DomainError> {
    if path.is_empty() { return Err(DomainError::ExpectedArray(String::new())); }
    let obj = root.as_object_mut().ok_or(DomainError::ExpectedObject("profile data"))?;
    if path.len() == 1 {
        let value = obj.entry(path[0].to_owned()).or_insert_with(|| JsonValue::Array(Vec::new()));
        return value.as_array_mut().ok_or_else(|| DomainError::ExpectedArray(collection_key(path)));
    }
    let child = obj.entry(path[0].to_owned()).or_insert_with(|| JsonValue::Object(BTreeMap::new()));
    if child.as_object().is_none() { return Err(DomainError::ExpectedObject("nested collection container")); }
    array_at_mut_create(child, &path[1..])
}

pub fn required_string<'a>(payload: &'a JsonValue, key: &'static str, max: usize) -> Result<&'a str, DomainError> {
    let value = payload.get(key).and_then(JsonValue::as_str).ok_or(DomainError::MissingString(key))?;
    if value.is_empty() { return Err(DomainError::MissingString(key)); }
    if value.chars().count() > max { return Err(DomainError::StringTooLong(key)); }
    Ok(value)
}

pub fn required_revision(payload: &JsonValue) -> Result<u64, DomainError> {
    let value = payload.get("expectedRevision").and_then(JsonValue::as_u64_exact).ok_or(DomainError::InvalidRevision)?;
    if value > MAX_SAFE_JSON_INTEGER { return Err(DomainError::InvalidRevision); }
    Ok(value)
}

fn scalar_id(value: Option<&JsonValue>) -> Option<String> {
    let value = value?;
    let text = match value {
        JsonValue::String(v) => v.clone(),
        JsonValue::Number(v) => v.clone(),
        _ => return None,
    };
    if text.is_empty() { None } else { Some(text) }
}

fn string_field<'a>(obj: &'a JsonValue, key: &str) -> Option<&'a str> { obj.get(key)?.as_str() }
fn scalar_field(obj: &JsonValue, key: &str) -> Option<String> { scalar_id(obj.get(key)) }
fn field_is(obj: &JsonValue, key: &str, expected: &str) -> bool { string_field(obj,key) == Some(expected) }

pub fn entity_ids(root: &JsonValue, path: &[&str]) -> BTreeSet<String> {
    array_at(root,path).unwrap_or(&[]).iter().filter_map(|x| scalar_field(x,"id")).collect()
}

fn issue(kind: &str, source_collection: &str, source: &JsonValue, field: &str, ref_collection: &str, ref_id: String, severity: &str, legacy_rule: bool) -> ReferenceIssue {
    ReferenceIssue {
        kind:kind.to_owned(), severity:severity.to_owned(), source_collection:source_collection.to_owned(),
        source_id:scalar_field(source,"id").unwrap_or_default(), field:field.to_owned(), ref_collection:ref_collection.to_owned(),
        ref_id, legacy_rule,
    }
}

fn check_ref(issues: &mut Vec<ReferenceIssue>, source: &JsonValue, source_collection: &str, field: &str, valid: &BTreeSet<String>, kind: &str, ref_collection: &str, severity: &str, legacy: bool) {
    if let Some(id)=scalar_field(source,field) { if !valid.contains(&id) { issues.push(issue(kind,source_collection,source,field,ref_collection,id,severity,legacy)); } }
}

pub fn build_reference_issues(data: &JsonValue) -> Result<Vec<ReferenceIssue>, DomainError> {
    if data.as_object().is_none() { return Err(DomainError::ExpectedObject("profile data")); }
    let tx_ids=entity_ids(data,&["transacoes"]); let fixed_ids=entity_ids(data,&["fixas"]); let sub_ids=entity_ids(data,&["assinaturas"]);
    let charge_ids=entity_ids(data,&["assinaturaCobrancas"]); let agenda_ids=entity_ids(data,&["agenda"]); let tag_ids=entity_ids(data,&["tags"]);
    let mut account_ids=entity_ids(data,&["contas"]); account_ids.insert(CARTEIRA_CONTA_ID.to_owned());
    let card_ids=entity_ids(data,&["cartoes"]); let goal_ids=entity_ids(data,&["metas"]); let reserve_ids=entity_ids(data,&["reservas","boxes"]);
    let reserve_move_ids=entity_ids(data,&["reservas","moves"]); let position_ids=entity_ids(data,&["moedasEstrangeiras","positions"]);
    let mut issues=Vec::new();

    for rec in array_at(data,&["fixaPagamentos"]).unwrap_or(&[]) {
        check_ref(&mut issues,rec,"fixaPagamentos","fixaId",&fixed_ids,"pagamento_sem_despesa","fixas","error",true);
        if field_is(rec,"origemPagamento","conta") { check_ref(&mut issues,rec,"fixaPagamentos","accountId",&account_ids,"pagamento_fixa_sem_conta","contas","warning",false); }
        if field_is(rec,"origemPagamento","reserva") {
            check_ref(&mut issues,rec,"fixaPagamentos","reservaId",&reserve_ids,"pagamento_fixa_sem_reserva","reservas.boxes","warning",false);
            check_ref(&mut issues,rec,"fixaPagamentos","reservaMoveId",&reserve_move_ids,"pagamento_fixa_sem_movimento_reserva","reservas.moves","warning",false);
        }
    }
    for rec in array_at(data,&["assinaturaCobrancas"]).unwrap_or(&[]) { check_ref(&mut issues,rec,"assinaturaCobrancas","assinaturaId",&sub_ids,"cobranca_sem_assinatura","assinaturas","error",true); }
    for rec in array_at(data,&["transferencias"]).unwrap_or(&[]) {
        let origem=scalar_field(rec,"origemAccountId").or_else(||scalar_field(rec,"origemId"));
        let destino=scalar_field(rec,"destinoAccountId").or_else(||scalar_field(rec,"destinoId"));
        if matches!(string_field(rec,"origemTipo"),Some("conta") | Some("carteira")) { if let Some(id)=origem { if !account_ids.contains(&id){issues.push(issue("transferencia_sem_origem","transferencias",rec,"origemId","contas",id,"error",true));}} }
        if matches!(string_field(rec,"destinoTipo"),Some("conta") | Some("carteira")) { if let Some(id)=destino { if !account_ids.contains(&id){issues.push(issue("transferencia_sem_destino","transferencias",rec,"destinoId","contas",id,"error",true));}} }
        if field_is(rec,"origemTipo","reserva") { check_ref(&mut issues,rec,"transferencias","origemId",&reserve_ids,"transferencia_sem_reserva_origem","reservas.boxes","warning",false); }
        if field_is(rec,"destinoTipo","reserva") { check_ref(&mut issues,rec,"transferencias","destinoId",&reserve_ids,"transferencia_sem_reserva_destino","reservas.boxes","warning",false); }
        for field in ["origemMoveId","destinoMoveId","reservaMoveId"] { check_ref(&mut issues,rec,"transferencias",field,&reserve_move_ids,"transferencia_sem_movimento_reserva","reservas.moves","warning",false); }
    }
    for rec in array_at(data,&["refunds"]).unwrap_or(&[]) { check_ref(&mut issues,rec,"refunds","transactionId",&tx_ids,"refund_sem_transacao","transacoes","warning",false); }
    for rec in array_at(data,&["reservas","moves"]).unwrap_or(&[]) {
        if let Some(id)=scalar_field(rec,"boxId").or_else(||scalar_field(rec,"reservaId")) { if !reserve_ids.contains(&id){issues.push(issue("movimento_sem_reserva","reservas.moves",rec,"boxId","reservas.boxes",id,"warning",false));} }
    }
    for (coll,kind) in [("moves","movimento_cambio_sem_posicao"),("rateHistory","cotacao_sem_posicao")] {
        for rec in array_at(data,&["moedasEstrangeiras",coll]).unwrap_or(&[]) { check_ref(&mut issues,rec,&format!("moedasEstrangeiras.{coll}"),"positionId",&position_ids,kind,"moedasEstrangeiras.positions","warning",false); }
    }
    for rec in array_at(data,&["notificacoes"]).unwrap_or(&[]) { check_ref(&mut issues,rec,"notificacoes","lembreteId",&agenda_ids,"notificacao_sem_lembrete","agenda","warning",false); }
    for rec in array_at(data,&["transacoes"]).unwrap_or(&[]) {
        check_ref(&mut issues,rec,"transacoes","accountId",&account_ids,"transacao_sem_conta","contas","warning",false);
        if let Some(tags)=rec.get("tagIds").and_then(JsonValue::as_array) { for tag in tags.iter().filter_map(|x|scalar_id(Some(x))) { if !tag_ids.contains(&tag){issues.push(issue("transacao_sem_tag","transacoes",rec,"tagIds","tags",tag,"warning",false));} } }
        check_ref(&mut issues,rec,"transacoes","viaAssinaturaId",&sub_ids,"transacao_sem_assinatura","assinaturas","warning",false);
        check_ref(&mut issues,rec,"transacoes","assinaturaCobrancaId",&charge_ids,"transacao_sem_cobranca_assinatura","assinaturaCobrancas","warning",false);
        if let Some(id)=scalar_field(rec,"reservaOrigemId").or_else(||scalar_field(rec,"reservaBoxId")) { if !reserve_ids.contains(&id){issues.push(issue("transacao_sem_reserva","transacoes",rec,"reservaOrigemId","reservas.boxes",id,"warning",false));} }
        for field in ["reservaMoveId","reservaOrigemMoveId"] { check_ref(&mut issues,rec,"transacoes",field,&reserve_move_ids,"transacao_sem_movimento_reserva","reservas.moves","warning",false); }
    }
    for rec in array_at(data,&["assinaturas"]).unwrap_or(&[]) {
        check_ref(&mut issues,rec,"assinaturas","accountId",&account_ids,"assinatura_sem_conta","contas","warning",false);
        check_ref(&mut issues,rec,"assinaturas","cartaoId",&card_ids,"assinatura_sem_cartao","cartoes","warning",false);
        check_ref(&mut issues,rec,"assinaturas","reservaId",&reserve_ids,"assinatura_sem_reserva","reservas.boxes","warning",false);
    }
    for rec in array_at(data,&["boletos"]).unwrap_or(&[]) {
        check_ref(&mut issues,rec,"boletos","accountId",&account_ids,"boleto_sem_conta","contas","warning",false);
        check_ref(&mut issues,rec,"boletos","despesaFixaId",&fixed_ids,"boleto_sem_despesa_fixa","fixas","warning",false);
        let mut refs=BTreeSet::new(); if let Some(id)=scalar_field(rec,"despesaTransacaoId"){refs.insert(id);} if let Some(arr)=rec.get("despesaTransacaoIds").and_then(JsonValue::as_array){refs.extend(arr.iter().filter_map(|x|scalar_id(Some(x))));}
        for id in refs { if !tx_ids.contains(&id){issues.push(issue("boleto_sem_transacao_espelho","boletos",rec,"despesaTransacaoIds","transacoes",id,"warning",false));} }
        if let Some(payments)=rec.get("pagamentos").and_then(JsonValue::as_array) { for payment in payments { check_ref(&mut issues,payment,"boletos.pagamentos","accountId",&account_ids,"pagamento_boleto_sem_conta","contas","warning",false); } }
    }
    for rec in array_at(data,&["metas"]).unwrap_or(&[]) { check_ref(&mut issues,rec,"metas","reservaId",&reserve_ids,"meta_sem_reserva","reservas.boxes","warning",false); }
    for rec in array_at(data,&["reservas","boxes"]).unwrap_or(&[]) {
        check_ref(&mut issues,rec,"reservas.boxes","metaId",&goal_ids,"reserva_sem_meta","metas","warning",false);
        check_ref(&mut issues,rec,"reservas.boxes","accountId",&account_ids,"reserva_sem_conta","contas","warning",false);
        check_ref(&mut issues,rec,"reservas.boxes","agendaReminderId",&agenda_ids,"reserva_sem_lembrete","agenda","warning",false);
    }

    let mut parcel_ids=BTreeSet::new();
    for card in array_at(data,&["cartoes"]).unwrap_or(&[]) {
        if let Some(parcels)=card.get("parcelas").and_then(JsonValue::as_array) { for parcel in parcels {
            if let Some(id)=scalar_field(parcel,"id"){parcel_ids.insert(id);}
            check_ref(&mut issues,parcel,"cartoes.parcelas","despesaFixaId",&fixed_ids,"parcela_sem_despesa_fixa","fixas","warning",false);
            let mut refs=BTreeSet::new(); if let Some(id)=scalar_field(parcel,"despesaTransacaoId"){refs.insert(id);} if let Some(arr)=parcel.get("despesaTransacaoIds").and_then(JsonValue::as_array){refs.extend(arr.iter().filter_map(|x|scalar_id(Some(x))));}
            for id in refs { if !tx_ids.contains(&id){issues.push(issue("parcela_sem_transacao_espelho","cartoes.parcelas",parcel,"despesaTransacaoIds","transacoes",id,"warning",false));} }
            check_ref(&mut issues,parcel,"cartoes.parcelas","viaAssinaturaId",&sub_ids,"parcela_sem_assinatura","assinaturas","warning",false);
            check_ref(&mut issues,parcel,"cartoes.parcelas","assinaturaCobrancaId",&charge_ids,"parcela_sem_cobranca_assinatura","assinaturaCobrancas","warning",false);
        }}
        if let Some(payments)=card.get("faturasPagas").and_then(JsonValue::as_array) { for payment in payments {
            check_ref(&mut issues,payment,"cartoes.faturasPagas","accountId",&account_ids,"fatura_paga_sem_conta","contas","warning",false);
            check_ref(&mut issues,payment,"cartoes.faturasPagas","reservaId",&reserve_ids,"fatura_paga_sem_reserva","reservas.boxes","warning",false);
            check_ref(&mut issues,payment,"cartoes.faturasPagas","reservaMoveId",&reserve_move_ids,"fatura_paga_sem_movimento_reserva","reservas.moves","warning",false);
        }}
    }
    for rec in array_at(data,&["transacoes"]).unwrap_or(&[]) {
        check_ref(&mut issues,rec,"transacoes","viaCartaoId",&card_ids,"transacao_sem_cartao","cartoes","warning",false);
        check_ref(&mut issues,rec,"transacoes","viaParcelaId",&parcel_ids,"transacao_sem_parcela","cartoes.parcelas","warning",false);
    }
    for rec in array_at(data,&["fixas"]).unwrap_or(&[]) {
        check_ref(&mut issues,rec,"fixas","viaCartaoId",&card_ids,"fixa_sem_cartao","cartoes","warning",false);
        check_ref(&mut issues,rec,"fixas","viaParcelaId",&parcel_ids,"fixa_sem_parcela","cartoes.parcelas","warning",false);
    }
    for rec in array_at(data,&["agenda"]).unwrap_or(&[]) { check_ref(&mut issues,rec,"agenda","reservaId",&reserve_ids,"lembrete_sem_reserva","reservas.boxes","warning",false); }
    for rec in array_at(data,&["assinaturaCobrancas"]).unwrap_or(&[]) {
        check_ref(&mut issues,rec,"assinaturaCobrancas","parcelaId",&parcel_ids,"cobranca_sem_parcela","cartoes.parcelas","warning",false);
        check_ref(&mut issues,rec,"assinaturaCobrancas","transacaoId",&tx_ids,"cobranca_sem_transacao","transacoes","warning",false);
        check_ref(&mut issues,rec,"assinaturaCobrancas","accountId",&account_ids,"cobranca_sem_conta","contas","warning",false);
        check_ref(&mut issues,rec,"assinaturaCobrancas","cartaoId",&card_ids,"cobranca_sem_cartao","cartoes","warning",false);
        check_ref(&mut issues,rec,"assinaturaCobrancas","reservaId",&reserve_ids,"cobranca_sem_reserva","reservas.boxes","warning",false);
    }
    for rec in array_at(data,&["refunds"]).unwrap_or(&[]) {
        check_ref(&mut issues,rec,"refunds","cardId",&card_ids,"refund_sem_cartao","cartoes","warning",false);
        check_ref(&mut issues,rec,"refunds","purchaseId",&parcel_ids,"refund_sem_compra","cartoes.parcelas","warning",false);
        check_ref(&mut issues,rec,"refunds","reserveBoxId",&reserve_ids,"refund_sem_reserva","reservas.boxes","warning",false);
    }
    for rec in array_at(data,&["estornos"]).unwrap_or(&[]) {
        if field_is(rec,"tipo","fixa") { check_ref(&mut issues,rec,"estornos","refId",&fixed_ids,"estorno_sem_despesa_fixa","fixas","warning",false); }
        check_ref(&mut issues,rec,"estornos","reservaId",&reserve_ids,"estorno_sem_reserva","reservas.boxes","warning",false);
    }
    Ok(issues)
}

pub fn reference_report_json(data: &JsonValue) -> Result<JsonValue,DomainError> {
    let issues=build_reference_issues(data)?; let errors=issues.iter().filter(|x|x.severity=="error").count(); let warnings=issues.len()-errors;
    Ok(object([
        ("counts".to_owned(), object([("error".to_owned(),number_u64(errors as u64)),("warning".to_owned(),number_u64(warnings as u64))])),
        ("issues".to_owned(), JsonValue::Array(issues.into_iter().map(|x|x.to_json()).collect())),
        ("valid".to_owned(), JsonValue::Bool(errors==0)),
    ]))
}

pub fn newly_introduced_reference_issues(before:&JsonValue,after:&JsonValue)->Result<Vec<ReferenceIssue>,DomainError>{
    let existing:BTreeSet<_>=build_reference_issues(before)?.into_iter().map(|x|x.signature()).collect();
    Ok(build_reference_issues(after)?.into_iter().filter(|x|!existing.contains(&x.signature())).collect())
}

fn sync_tombstone_ids(data:&JsonValue,key:&str)->BTreeSet<String>{
    path_get(data,&["__syncMeta","tombstones",key]).and_then(JsonValue::as_object).map(|m|m.keys().cloned().collect()).unwrap_or_default()
}

pub fn uncovered_new_reference_issues(before:&JsonValue,after:&JsonValue)->Result<(Vec<ReferenceIssue>,Vec<ReferenceIssue>),DomainError>{
    let valid:BTreeSet<String>=crate::SYNCABLE_COLLECTION_PATHS.iter().map(|x|x.to_string()).collect(); let mut blocked=Vec::new();let mut covered=Vec::new();
    for issue in newly_introduced_reference_issues(before,after)? {
        let can_cover=valid.contains(&issue.ref_collection)&&!issue.ref_id.is_empty();
        let ok=can_cover && sync_tombstone_ids(after,&issue.ref_collection).contains(&issue.ref_id) && !sync_tombstone_ids(before,&issue.ref_collection).contains(&issue.ref_id);
        if ok{covered.push(issue)}else{blocked.push(issue)}
    }
    Ok((blocked,covered))
}

pub fn detect_suspicious_profile_drop(before:&JsonValue,after:&JsonValue)->Vec<DropReason>{
    let mut out=Vec::new(); for path in CRITICAL_DATA_GUARD_PATHS { let old=array_at(before,path).map_or(0,|x|x.len()); let new=array_at(after,path).map_or(0,|x|x.len()); let key=collection_key(path);
        if old>0&&new==0{out.push(DropReason{key,before:old,after:new,kind:"zeroed"});}
        else if old>=5 && (new as f64) < (old as f64)*0.6 {out.push(DropReason{key,before:old,after:new,kind:"large-drop"});}
    } out
}

pub fn suspicious_drop_covered_by_new_tombstones(before:&JsonValue,after:&JsonValue,reasons:&[DropReason])->bool{
    for reason in reasons { let Some(path)=CRITICAL_DATA_GUARD_PATHS.iter().find(|p|collection_key(p)==reason.key) else{return false;};
        let before_ids=entity_ids(before,path);let after_ids=entity_ids(after,path);let removed:BTreeSet<_>=before_ids.difference(&after_ids).cloned().collect();let required=reason.before.saturating_sub(reason.after);
        if removed.len()<required{return false;} let bt=sync_tombstone_ids(before,&reason.key);let at=sync_tombstone_ids(after,&reason.key);let covered=removed.iter().filter(|id|at.contains(*id)&&!bt.contains(*id)).count();if covered<required{return false;}
    } true
}

pub fn record_sync_tombstone(data:&mut JsonValue,collection:&str,entity_id:&str,reason:&str,deleted_at_ms:u64)->Result<(),DomainError>{
    if !crate::SYNCABLE_COLLECTION_PATHS.iter().any(|x|*x==collection){return Err(DomainError::UnsupportedCollection(collection.to_owned()));}
    let root=data.as_object_mut().ok_or(DomainError::ExpectedObject("profile data"))?;
    let meta=root.entry("__syncMeta".to_owned()).or_insert_with(||JsonValue::Object(BTreeMap::new())).as_object_mut().ok_or(DomainError::ExpectedObject("__syncMeta"))?;
    let tombs=meta.entry("tombstones".to_owned()).or_insert_with(||JsonValue::Object(BTreeMap::new())).as_object_mut().ok_or(DomainError::ExpectedObject("tombstones"))?;
    let coll=tombs.entry(collection.to_owned()).or_insert_with(||JsonValue::Object(BTreeMap::new())).as_object_mut().ok_or(DomainError::ExpectedObject("collection tombstones"))?;
    coll.insert(entity_id.to_owned(), object([
        ("deletedAt".to_owned(),number_u64(deleted_at_ms)),("id".to_owned(),string(entity_id)),("reason".to_owned(),string(reason)),("source".to_owned(),string("desktop")),
    ])); Ok(())
}

pub fn apply_path_mutation(profile:&mut JsonValue,path:&[&str],action:&str,entity_id:Option<&str>,item:Option<&JsonValue>,patch:Option<&JsonValue>,generated_id:&str,deleted_at_ms:u64)->Result<MutationOutcome,DomainError>{
    let key=collection_key(path); if !crate::SYNCABLE_COLLECTION_PATHS.iter().any(|x|*x==key){return Err(DomainError::UnsupportedCollection(key));}
    let arr=array_at_mut_create(profile,path)?;
    match action {
        "create"=>{
            let mut entity=item.cloned().ok_or(DomainError::ExpectedObject("item"))?; let obj=entity.as_object_mut().ok_or(DomainError::ExpectedObject("item"))?;
            let id=scalar_id(obj.get("id")).unwrap_or_else(||generated_id.to_owned()); if id.is_empty(){return Err(DomainError::EntityIdRequired);} if arr.iter().any(|x|scalar_field(x,"id").as_deref()==Some(&id)){return Err(DomainError::EntityAlreadyExists(id));}
            obj.insert("id".to_owned(),string(&id)); arr.push(entity.clone()); Ok(MutationOutcome{changed:true,deleted:false,entity:Some(entity),entity_id:id})
        }
        "update"=>{
            let id=entity_id.filter(|x|!x.is_empty()).ok_or(DomainError::EntityIdRequired)?.to_owned(); let patch_obj=patch.and_then(JsonValue::as_object).ok_or(DomainError::InvalidPatch)?;
            let matches=arr.iter().enumerate().filter_map(|(i,x)|(scalar_field(x,"id").as_deref()==Some(&id)).then_some(i)).collect::<Vec<_>>();
            if matches.len()>1{return Err(DomainError::AmbiguousEntityId(id));}
            let idx=matches.first().copied().ok_or_else(||DomainError::EntityNotFound(id.clone()))?;
            let target=arr[idx].as_object_mut().ok_or(DomainError::ExpectedObject("entity"))?; for (k,v) in patch_obj {target.insert(k.clone(),v.clone());} target.insert("id".to_owned(),string(&id));
            Ok(MutationOutcome{changed:true,deleted:false,entity:Some(arr[idx].clone()),entity_id:id})
        }
        "delete"=>{
            let id=entity_id.filter(|x|!x.is_empty()).ok_or(DomainError::EntityIdRequired)?.to_owned();
            let matches=arr.iter().enumerate().filter_map(|(i,x)|(scalar_field(x,"id").as_deref()==Some(&id)).then_some(i)).collect::<Vec<_>>();
            if matches.len()>1{return Err(DomainError::AmbiguousEntityId(id));}
            let Some(idx)=matches.first().copied() else{return Ok(MutationOutcome{changed:false,deleted:false,entity:None,entity_id:id});};
            let removed=arr.remove(idx); let _ = deleted_at_ms; Ok(MutationOutcome{changed:true,deleted:true,entity:Some(removed),entity_id:id})
        }
        other=>Err(DomainError::UnsupportedAction(other.to_owned())),
    }
}

pub fn apply_entity_mutation(profile:&mut JsonValue,family:&str,action:&str,entity_id:Option<&str>,item:Option<&JsonValue>,patch:Option<&JsonValue>,generated_id:&str,deleted_at_ms:u64)->Result<MutationOutcome,DomainError>{
    let path=entity_path(family).ok_or_else(||DomainError::UnsupportedFamily(family.to_owned()))?; apply_path_mutation(profile,path,action,entity_id,item,patch,generated_id,deleted_at_ms)
}

pub fn validate_profile_transition(before:&JsonValue,after:&JsonValue)->Result<(Vec<DropReason>,usize),String>{
    let (blocked,covered)=uncovered_new_reference_issues(before,after).map_err(|e|format!("reference audit failed: {e:?}"))?;
    if let Some(first)=blocked.first(){return Err(format!("Compound profile save would create broken reference: {} ({}:{} -> {}:{})",first.kind,first.source_collection,first.source_id,first.ref_collection,first.ref_id));}
    let drops=detect_suspicious_profile_drop(before,after); if !drops.is_empty()&&!suspicious_drop_covered_by_new_tombstones(before,after,&drops){let details=drops.iter().map(|r|format!("{}:{}->{}",r.key,r.before,r.after)).collect::<Vec<_>>().join(", ");return Err(format!("Suspicious profile data drop blocked without new tombstone coverage: {details}"));}
    Ok((drops,covered.len()))
}
