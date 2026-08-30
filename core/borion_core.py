from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import shutil
import sqlite3
import struct
import tempfile
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, Optional

SCHEMA_VERSION = 6
BACKUP_FORMAT_VERSION = 1
BORION_ACCOUNT_BACKUP_TYPE = "borion-account-backup"


LEGACY_PROFILE_BACKUP_TYPE = "multicap-profile-backup"
LEGACY_CURRENT_JSON_FORMAT = "borion-current-json"
LEGACY_ACCOUNT_BACKUP_FORMAT = "borion-account-backup"
LEGACY_PROFILE_BACKUP_FORMAT = "multicap-profile-backup"


def _normalize_profile_record(profile: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(profile, dict):
        raise ValidationError("Profile must be an object")
    pid = str(profile.get("id") or "").strip()
    if not pid:
        raise ValidationError("Profile without id")
    out = copy.deepcopy(profile)
    out["id"] = pid
    if not str(out.get("name") or "").strip():
        out["name"] = "Perfil importado"
    return out


def detect_legacy_json_format(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Detect a real Borion 7.12.6-era JSON shape without trusting filenames.

    Supported today:
      * full account backup (`type=borion-account-backup`)
      * authoritative/current account snapshot (`profiles` + `dataByProfile`)
      * single-profile export (`type=multicap-profile-backup`, version 2)

    The detector never mutates the input. Unsupported or ambiguous roots fail closed.
    """
    if not isinstance(payload, dict):
        raise ValidationError("JSON root must be an object")
    typ = str(payload.get("type") or "").strip()
    if typ == BORION_ACCOUNT_BACKUP_TYPE:
        version = payload.get("backupSchema")
        if version not in (None, ""):
            try:
                parsed_version = int(version)
            except (TypeError, ValueError):
                raise ValidationError("Invalid legacy backup schema")
            if parsed_version > MAX_LEGACY_BACKUP_SCHEMA:
                raise ValidationError(f"Legacy backup schema {parsed_version} is newer than supported {MAX_LEGACY_BACKUP_SCHEMA}")
        return {
            "format": LEGACY_ACCOUNT_BACKUP_FORMAT,
            "version": version,
            "appVersion": payload.get("appVersion"),
        }
    if typ == LEGACY_PROFILE_BACKUP_TYPE:
        try:
            profile_version = int(payload.get("version") or 0)
        except (TypeError, ValueError):
            raise ValidationError("Invalid single-profile backup version")
        if profile_version != MAX_LEGACY_PROFILE_BACKUP_VERSION:
            raise ValidationError("Unsupported single-profile backup version")
        if not isinstance(payload.get("profile"), dict) or not isinstance(payload.get("data"), dict):
            raise ValidationError("Invalid single-profile backup")
        return {"format": LEGACY_PROFILE_BACKUP_FORMAT, "version": 2, "appVersion": payload.get("appVersion")}
    if "profiles" in payload or "dataByProfile" in payload:
        # current.json/account snapshots do not necessarily carry a `type`.
        if not isinstance(payload.get("profiles"), list) or not isinstance(payload.get("dataByProfile"), dict):
            raise ValidationError("Incomplete Borion current/account snapshot")
        schema = None
        meta = payload.get("__syncMeta640")
        if isinstance(meta, dict):
            schema = meta.get("schemaVersion")
        if schema is None and isinstance(payload.get("integrity"), dict):
            schema = payload["integrity"].get("schemaVersion")
        if schema not in (None, ""):
            try:
                parsed_schema = int(schema)
            except (TypeError, ValueError):
                raise ValidationError("Invalid current.json schema version")
            if parsed_schema > MAX_LEGACY_SYNC_SCHEMA:
                raise ValidationError(f"current.json schema {parsed_schema} is newer than supported {MAX_LEGACY_SYNC_SCHEMA}")
        return {"format": LEGACY_CURRENT_JSON_FORMAT, "version": schema, "appVersion": payload.get("appVersion")}
    raise ValidationError("Unrecognized Borion JSON format")


def normalize_legacy_json(payload: Dict[str, Any]) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Normalize supported legacy JSONs to the canonical account-backup envelope.

    No profile or profile-data field is discarded. Source format/version are returned
    separately and later persisted in app_meta for auditability.
    """
    info = detect_legacy_json_format(payload)
    fmt = info["format"]
    if fmt == LEGACY_ACCOUNT_BACKUP_FORMAT:
        normalized = copy.deepcopy(payload)
    elif fmt == LEGACY_CURRENT_JSON_FORMAT:
        normalized = copy.deepcopy(payload)
        normalized["type"] = BORION_ACCOUNT_BACKUP_TYPE
        # Do not invent a historical backupSchema. Preserve unknown as null.
        normalized.setdefault("backupSchema", None)
    elif fmt == LEGACY_PROFILE_BACKUP_FORMAT:
        profile = _normalize_profile_record(payload["profile"])
        pid = str(profile["id"])
        normalized = {
            "type": BORION_ACCOUNT_BACKUP_TYPE,
            "backupSchema": None,
            "appVersion": payload.get("appVersion"),
            "exportedAt": payload.get("exportedAt"),
            "profiles": [profile],
            "dataByProfile": {pid: copy.deepcopy(payload["data"])},
            "config": {},
            "__syncMeta640": {},
            "__legacySource": {
                "type": LEGACY_PROFILE_BACKUP_TYPE,
                "version": 2,
            },
        }
    else:  # defensive; detector should make this unreachable.
        raise ValidationError("Unsupported legacy JSON format")
    BorionDatabase.validate_legacy_backup(normalized)
    return normalized, info


def _duplicate_ids_for_collection(items: Any) -> list[str]:
    if not isinstance(items, list):
        return []
    seen: set[str] = set()
    dup: set[str] = set()
    for item in items:
        if not isinstance(item, dict) or item.get("id") in (None, ""):
            continue
        eid = str(item["id"])
        if eid in seen:
            dup.add(eid)
        seen.add(eid)
    return sorted(dup)


def build_legacy_import_preview(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Pure preview used before migration/restore. It never opens SQLite.

    The preview reports exact collection counts/hashes, duplicate IDs, reference
    warnings, and financial scalar fingerprints. It deliberately does not "repair"
    old data in memory.
    """
    normalized, info = normalize_legacy_json(payload)
    profiles = []
    total_records = 0
    total_money_fields = 0
    duplicate_count = 0
    issue_count = 0
    for profile in normalized["profiles"]:
        pid = str(profile["id"])
        data = normalized["dataByProfile"][pid]
        inventory = collection_inventory(data)
        duplicates: Dict[str, list[str]] = {}
        for path in SYNCABLE_COLLECTION_PATHS:
            dups = _duplicate_ids_for_collection(path_get(data, path))
            if dups:
                duplicates[collection_path_key(path)] = dups
                duplicate_count += len(dups)
        audit = build_reference_integrity_report(data)
        issue_count += len(audit.get("issues") or [])
        record_count = sum(int(x["count"]) for x in inventory.values())
        money_count = sum(int(x["moneyFieldCount"]) for x in inventory.values())
        total_records += record_count
        total_money_fields += money_count
        profiles.append({
            "id": pid,
            "name": str(profile.get("name") or ""),
            "recordCount": record_count,
            "moneyFieldCount": money_count,
            "collections": inventory,
            "duplicateIds": duplicates,
            "referenceIssues": copy.deepcopy(audit.get("issues") or []),
        })
    return {
        "sourceFormat": info["format"],
        "sourceVersion": info.get("version"),
        "sourceAppVersion": info.get("appVersion"),
        "profileCount": len(profiles),
        "recordCount": total_records,
        "moneyFieldCount": total_money_fields,
        "duplicateIdCount": duplicate_count,
        "referenceIssueCount": issue_count,
        "profiles": profiles,
        "canonicalInputSha256": sha256_bytes(canonical_json(normalized).encode("utf-8")),
    }


def compare_legacy_roundtrip(source_payload: Dict[str, Any], exported_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Compare migration source and exported snapshot at entity + money level.

    Wrapper/checksum metadata may legitimately differ after Desktop import, so the
    comparison focuses on profile metadata, every syncable collection, and exact
    monetary fingerprints.
    """
    source, _ = normalize_legacy_json(source_payload)
    exported, _ = normalize_legacy_json(exported_payload)
    src_profiles = {str(p["id"]): p for p in source["profiles"]}
    dst_profiles = {str(p["id"]): p for p in exported["profiles"]}
    errors: list[Dict[str, Any]] = []
    if set(src_profiles) != set(dst_profiles):
        errors.append({"kind": "profile_ids", "before": sorted(src_profiles), "after": sorted(dst_profiles)})
    if canonical_json(source.get("config") or {}) != canonical_json(exported.get("config") or {}):
        errors.append({"kind": "account_config"})
    if canonical_json(source.get("__syncMeta640") or {}) != canonical_json(exported.get("__syncMeta640") or {}):
        errors.append({"kind": "sync_metadata"})
    # Preserve unknown/non-derived root metadata too. Checksums/profileCount are
    # intentionally recomputed on export and are therefore excluded here.
    derived_root_keys = {"profiles", "dataByProfile", "config", "__syncMeta640", "integrity", "snapshotChecksum", "profileCount"}
    src_root = {k: copy.deepcopy(v) for k, v in source.items() if k not in derived_root_keys}
    dst_root = {k: copy.deepcopy(v) for k, v in exported.items() if k not in derived_root_keys}
    if canonical_json(src_root) != canonical_json(dst_root):
        errors.append({"kind": "root_metadata"})
    common = sorted(set(src_profiles) & set(dst_profiles))
    for pid in common:
        if canonical_json(src_profiles[pid]) != canonical_json(dst_profiles[pid]):
            errors.append({"kind": "profile_metadata", "profileId": pid})
        src_data = source["dataByProfile"][pid]
        dst_data = exported["dataByProfile"][pid]
        if canonical_json(src_data) != canonical_json(dst_data):
            errors.append({
                "kind": "profile_payload", "profileId": pid,
                "beforeSha256": sha256_bytes(canonical_json(src_data).encode("utf-8")),
                "afterSha256": sha256_bytes(canonical_json(dst_data).encode("utf-8")),
            })
        src_inv = collection_inventory(src_data)
        dst_inv = collection_inventory(dst_data)
        for key in src_inv:
            a, b = src_inv[key], dst_inv[key]
            for field in ("count", "canonicalSha256", "idsSha256", "moneySha256", "moneyFieldCount"):
                if a[field] != b[field]:
                    errors.append({
                        "kind": "collection_mismatch", "profileId": pid,
                        "collection": key, "field": field, "before": a[field], "after": b[field],
                    })
    return {"ok": not errors, "errors": errors, "profileCount": len(src_profiles)}
MAX_ARCHIVE_FILES = 64
MAX_ARCHIVE_UNCOMPRESSED = 2 * 1024 * 1024 * 1024
MAX_SINGLE_FILE = 1024 * 1024 * 1024
MAX_COMPRESSION_RATIO = 250
MAX_LEGACY_BACKUP_SCHEMA = 5352
MAX_LEGACY_SYNC_SCHEMA = 6401
MAX_LEGACY_PROFILE_BACKUP_VERSION = 2

# Exact inventory from Borion 7.12.6 BORION_SYNCABLE_COLLECTIONS.
# Tuple form avoids ambiguous dotted object keys and lets the migration layer
# address nested collections without mutating the legacy payload.
SYNCABLE_COLLECTION_PATHS = (
    ("transacoes",), ("tags",), ("refunds",), ("fixas",), ("fixaPagamentos",),
    ("estornos",), ("liquidez",), ("bens",), ("contas",), ("cartoes",),
    ("boletos",), ("transferencias",), ("agenda",), ("metas",),
    ("notificacoes",), ("assinaturas",), ("assinaturaCobrancas",),
    ("importBatches",), ("accountMigrationReview",),
    ("investimentos", "emCaixa"), ("investimentos", "ativos"),
    ("moedasEstrangeiras", "positions"), ("moedasEstrangeiras", "moves"),
    ("moedasEstrangeiras", "rateHistory"),
    ("reservas", "boxes"), ("reservas", "moves"), ("reservas", "monthlyReports"),
    ("cheques", "items"), ("notes", "items"),
)

MONEY_FIELD_NAMES = frozenset({
    "valor", "value", "amount", "total", "saldo", "saldoInicial", "saldoAntes",
    "saldoDepois", "valorAtual", "limite", "limit", "brlAmount", "valorPago",
    "valorParcela", "valorTotal", "meta", "valorMeta", "valorAlvo", "custo",
    "preco", "price", "principal", "juros", "rendimento", "rentabilidadeValor",
})


def collection_path_key(path: Iterable[str]) -> str:
    return ".".join(path)


def path_get(obj: Any, path: Iterable[str]) -> Any:
    cur = obj
    for part in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def path_get_or_create_list(obj: Dict[str, Any], path: Iterable[str]) -> list[Any]:
    parts = list(path)
    if not parts:
        raise ValidationError("Collection path cannot be empty")
    cur: Dict[str, Any] = obj
    for part in parts[:-1]:
        nxt = cur.get(part)
        if nxt is None:
            nxt = {}
            cur[part] = nxt
        if not isinstance(nxt, dict):
            raise ValidationError(f"Invalid nested collection container: {part}")
        cur = nxt
    leaf = parts[-1]
    value = cur.get(leaf)
    if value is None:
        value = []
        cur[leaf] = value
    if not isinstance(value, list):
        raise ValidationError(f"Collection is not an array: {collection_path_key(parts)}")
    return value


def empty_profile_data() -> Dict[str, Any]:
    data: Dict[str, Any] = {}
    for path in SYNCABLE_COLLECTION_PATHS:
        path_get_or_create_list(data, path)
    return data


def _money_fingerprint(value: Any, prefix: str = "") -> list[tuple[str, str]]:
    """Return exact decimal text for known financial scalar fields.

    This is an audit fingerprint, not a financial total: adding unrelated balances,
    limits and expenses would be semantically wrong. The tuple hash proves each
    tracked amount survived migration at the same structural path.
    """
    from decimal import Decimal, InvalidOperation
    out: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for key in sorted(value):
            child = value[key]
            child_path = f"{prefix}.{key}" if prefix else str(key)
            if key in MONEY_FIELD_NAMES and isinstance(child, (int, float, str)) and not isinstance(child, bool):
                try:
                    out.append((child_path, format(Decimal(str(child)), "f")))
                except (InvalidOperation, ValueError):
                    pass
            out.extend(_money_fingerprint(child, child_path))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            out.extend(_money_fingerprint(child, f"{prefix}[{i}]"))
    return out


def collection_inventory(data: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    result: Dict[str, Dict[str, Any]] = {}
    for path in SYNCABLE_COLLECTION_PATHS:
        key = collection_path_key(path)
        raw = path_get(data, path)
        items = raw if isinstance(raw, list) else []
        ids = [str(x.get("id")) for x in items if isinstance(x, dict) and x.get("id") is not None]
        money = []
        for i, item in enumerate(items):
            if isinstance(item, dict):
                money.extend((f"{i}:{p}", v) for p, v in _money_fingerprint(item))
        result[key] = {
            "count": len(items),
            "canonicalSha256": sha256_bytes(canonical_json(items).encode("utf-8")),
            "idsSha256": sha256_bytes(canonical_json(ids).encode("utf-8")),
            "moneySha256": sha256_bytes(canonical_json(money).encode("utf-8")),
            "moneyFieldCount": len(money),
        }
    return result


# Relationships already present in Borion 7.12.6. The first three groups are a
# direct port of borionFindBrokenReferences() from core/01d-data-guard.js. Extra
# checks below are diagnostic-only and are derived from fields used by the current
# UI. Legacy payloads are NEVER rewritten or rejected merely because a warning
# exists; new targeted CRUD can validate the reference before creating fresh data.
CARTEIRA_CONTA_ID = "carteira-fixa"


def _entity_ids(items: Any) -> set[str]:
    if not isinstance(items, list):
        return set()
    return {str(x.get("id")) for x in items if isinstance(x, dict) and x.get("id") not in (None, "")}


def _issue(kind: str, source_collection: str, source: Dict[str, Any], field: str,
           ref_collection: str, ref_id: Any, *, severity: str = "warning",
           legacy_rule: bool = False) -> Dict[str, Any]:
    return {
        "kind": kind,
        "severity": severity,
        "sourceCollection": source_collection,
        "sourceId": str(source.get("id") or ""),
        "field": field,
        "refCollection": ref_collection,
        "refId": str(ref_id),
        "legacyRule": bool(legacy_rule),
    }


def build_reference_integrity_report(data: Dict[str, Any]) -> Dict[str, Any]:
    """Audit cross-entity references without mutating legacy data.

    `legacyRule=True` means the rule is copied from Borion 7.12.6 Data Guard.
    Additional rules are warnings only, because historic Borion data sometimes
    intentionally retains snapshots after the referenced entity was removed.
    """
    if not isinstance(data, dict):
        raise ValidationError("Profile data must be an object")
    issues: list[Dict[str, Any]] = []

    tx_ids = _entity_ids(data.get("transacoes"))
    fixed_ids = _entity_ids(data.get("fixas"))
    sub_ids = _entity_ids(data.get("assinaturas"))
    charge_ids = _entity_ids(data.get("assinaturaCobrancas"))
    agenda_ids = _entity_ids(data.get("agenda"))
    tag_ids = _entity_ids(data.get("tags"))
    account_ids = _entity_ids(data.get("contas")) | {CARTEIRA_CONTA_ID}
    card_ids = _entity_ids(data.get("cartoes"))
    goal_ids = _entity_ids(data.get("metas"))

    reservas = data.get("reservas") if isinstance(data.get("reservas"), dict) else {}
    reserve_ids = _entity_ids(reservas.get("boxes"))
    reserve_move_ids = _entity_ids(reservas.get("moves"))

    fx = data.get("moedasEstrangeiras") if isinstance(data.get("moedasEstrangeiras"), dict) else {}
    position_ids = _entity_ids(fx.get("positions"))

    # Exact 7.12.6 Data Guard rules.
    for rec in data.get("fixaPagamentos") or []:
        if not isinstance(rec, dict):
            continue
        if rec.get("fixaId") and str(rec["fixaId"]) not in fixed_ids:
            issues.append(_issue("pagamento_sem_despesa", "fixaPagamentos", rec, "fixaId", "fixas", rec["fixaId"], severity="error", legacy_rule=True))
        if rec.get("origemPagamento") == "conta" and rec.get("accountId") and str(rec["accountId"]) not in account_ids:
            issues.append(_issue("pagamento_fixa_sem_conta", "fixaPagamentos", rec, "accountId", "contas", rec["accountId"]))
        if rec.get("origemPagamento") == "reserva":
            if rec.get("reservaId") and str(rec["reservaId"]) not in reserve_ids:
                issues.append(_issue("pagamento_fixa_sem_reserva", "fixaPagamentos", rec, "reservaId", "reservas.boxes", rec["reservaId"]))
            if rec.get("reservaMoveId") and str(rec["reservaMoveId"]) not in reserve_move_ids:
                issues.append(_issue("pagamento_fixa_sem_movimento_reserva", "fixaPagamentos", rec, "reservaMoveId", "reservas.moves", rec["reservaMoveId"]))
    for rec in data.get("assinaturaCobrancas") or []:
        if isinstance(rec, dict) and rec.get("assinaturaId") and str(rec["assinaturaId"]) not in sub_ids:
            issues.append(_issue("cobranca_sem_assinatura", "assinaturaCobrancas", rec, "assinaturaId", "assinaturas", rec["assinaturaId"], severity="error", legacy_rule=True))
    for rec in data.get("transferencias") or []:
        if not isinstance(rec, dict):
            continue
        origem_id = rec.get("origemAccountId") or rec.get("origemId")
        destino_id = rec.get("destinoAccountId") or rec.get("destinoId")
        if rec.get("origemTipo") in ("conta", "carteira") and origem_id and str(origem_id) not in account_ids:
            issues.append(_issue("transferencia_sem_origem", "transferencias", rec, "origemId", "contas", origem_id, severity="error", legacy_rule=True))
        if rec.get("destinoTipo") in ("conta", "carteira") and destino_id and str(destino_id) not in account_ids:
            issues.append(_issue("transferencia_sem_destino", "transferencias", rec, "destinoId", "contas", destino_id, severity="error", legacy_rule=True))
        if rec.get("origemTipo") == "reserva" and rec.get("origemId") and str(rec["origemId"]) not in reserve_ids:
            issues.append(_issue("transferencia_sem_reserva_origem", "transferencias", rec, "origemId", "reservas.boxes", rec["origemId"]))
        if rec.get("destinoTipo") == "reserva" and rec.get("destinoId") and str(rec["destinoId"]) not in reserve_ids:
            issues.append(_issue("transferencia_sem_reserva_destino", "transferencias", rec, "destinoId", "reservas.boxes", rec["destinoId"]))
        for field in ("origemMoveId", "destinoMoveId", "reservaMoveId"):
            if rec.get(field) and str(rec[field]) not in reserve_move_ids:
                issues.append(_issue("transferencia_sem_movimento_reserva", "transferencias", rec, field, "reservas.moves", rec[field]))

    # Additional relations that are explicitly used by current 7.12.6 code.
    for rec in data.get("refunds") or []:
        if isinstance(rec, dict) and rec.get("transactionId") and str(rec["transactionId"]) not in tx_ids:
            issues.append(_issue("refund_sem_transacao", "refunds", rec, "transactionId", "transacoes", rec["transactionId"]))
    for rec in reservas.get("moves") or []:
        if isinstance(rec, dict):
            rid = rec.get("boxId") or rec.get("reservaId")
            if rid and str(rid) not in reserve_ids:
                issues.append(_issue("movimento_sem_reserva", "reservas.moves", rec, "boxId", "reservas.boxes", rid))
    for coll in ("moves", "rateHistory"):
        for rec in fx.get(coll) or []:
            if isinstance(rec, dict) and rec.get("positionId") and str(rec["positionId"]) not in position_ids:
                issues.append(_issue("movimento_cambio_sem_posicao" if coll == "moves" else "cotacao_sem_posicao", f"moedasEstrangeiras.{coll}", rec, "positionId", "moedasEstrangeiras.positions", rec["positionId"]))
    for rec in data.get("notificacoes") or []:
        if isinstance(rec, dict) and rec.get("lembreteId") and str(rec["lembreteId"]) not in agenda_ids:
            issues.append(_issue("notificacao_sem_lembrete", "notificacoes", rec, "lembreteId", "agenda", rec["lembreteId"]))
    for rec in data.get("transacoes") or []:
        if not isinstance(rec, dict):
            continue
        aid = rec.get("accountId")
        if aid and str(aid) not in account_ids:
            issues.append(_issue("transacao_sem_conta", "transacoes", rec, "accountId", "contas", aid))
        for tid in rec.get("tagIds") or []:
            if tid and str(tid) not in tag_ids:
                issues.append(_issue("transacao_sem_tag", "transacoes", rec, "tagIds", "tags", tid))
        sid = rec.get("viaAssinaturaId")
        if sid and str(sid) not in sub_ids:
            issues.append(_issue("transacao_sem_assinatura", "transacoes", rec, "viaAssinaturaId", "assinaturas", sid))
        cid = rec.get("assinaturaCobrancaId")
        if cid and str(cid) not in charge_ids:
            issues.append(_issue("transacao_sem_cobranca_assinatura", "transacoes", rec, "assinaturaCobrancaId", "assinaturaCobrancas", cid))
    for rec in data.get("transacoes") or []:
        if not isinstance(rec, dict):
            continue
        reserve_id = rec.get("reservaOrigemId") or rec.get("reservaBoxId")
        if reserve_id and str(reserve_id) not in reserve_ids:
            issues.append(_issue("transacao_sem_reserva", "transacoes", rec, "reservaOrigemId", "reservas.boxes", reserve_id))
        for field in ("reservaMoveId", "reservaOrigemMoveId"):
            if rec.get(field) and str(rec[field]) not in reserve_move_ids:
                issues.append(_issue("transacao_sem_movimento_reserva", "transacoes", rec, field, "reservas.moves", rec[field]))

    for rec in data.get("assinaturas") or []:
        if not isinstance(rec, dict):
            continue
        aid, cid, rid = rec.get("accountId"), rec.get("cartaoId"), rec.get("reservaId")
        if aid and str(aid) not in account_ids:
            issues.append(_issue("assinatura_sem_conta", "assinaturas", rec, "accountId", "contas", aid))
        if cid and str(cid) not in card_ids:
            issues.append(_issue("assinatura_sem_cartao", "assinaturas", rec, "cartaoId", "cartoes", cid))
        if rid and str(rid) not in reserve_ids:
            issues.append(_issue("assinatura_sem_reserva", "assinaturas", rec, "reservaId", "reservas.boxes", rid))
    for rec in data.get("boletos") or []:
        if not isinstance(rec, dict):
            continue
        if rec.get("accountId") and str(rec["accountId"]) not in account_ids:
            issues.append(_issue("boleto_sem_conta", "boletos", rec, "accountId", "contas", rec["accountId"]))
        if rec.get("despesaFixaId") and str(rec["despesaFixaId"]) not in fixed_ids:
            issues.append(_issue("boleto_sem_despesa_fixa", "boletos", rec, "despesaFixaId", "fixas", rec["despesaFixaId"]))
        tx_refs = []
        if rec.get("despesaTransacaoId"):
            tx_refs.append(rec.get("despesaTransacaoId"))
        if isinstance(rec.get("despesaTransacaoIds"), list):
            tx_refs.extend(rec.get("despesaTransacaoIds") or [])
        for tx_id in {str(x) for x in tx_refs if x not in (None, "")}:
            if tx_id not in tx_ids:
                issues.append(_issue("boleto_sem_transacao_espelho", "boletos", rec, "despesaTransacaoIds", "transacoes", tx_id))
        for payment in rec.get("pagamentos") or []:
            if isinstance(payment, dict) and payment.get("accountId") and str(payment["accountId"]) not in account_ids:
                issues.append(_issue("pagamento_boleto_sem_conta", "boletos.pagamentos", payment, "accountId", "contas", payment["accountId"]))

    for rec in data.get("metas") or []:
        if isinstance(rec, dict) and rec.get("reservaId") and str(rec["reservaId"]) not in reserve_ids:
            issues.append(_issue("meta_sem_reserva", "metas", rec, "reservaId", "reservas.boxes", rec["reservaId"]))
    for rec in reservas.get("boxes") or []:
        if not isinstance(rec, dict):
            continue
        if rec.get("metaId") and str(rec["metaId"]) not in goal_ids:
            issues.append(_issue("reserva_sem_meta", "reservas.boxes", rec, "metaId", "metas", rec["metaId"]))
        if rec.get("accountId") and str(rec["accountId"]) not in account_ids:
            issues.append(_issue("reserva_sem_conta", "reservas.boxes", rec, "accountId", "contas", rec["accountId"]))
        if rec.get("agendaReminderId") and str(rec["agendaReminderId"]) not in agenda_ids:
            issues.append(_issue("reserva_sem_lembrete", "reservas.boxes", rec, "agendaReminderId", "agenda", rec["agendaReminderId"]))

    # Card installments live nested inside cards and therefore need their own ID set.
    # Borion 7.12.6 also stores the reverse links from a parcel to the expense mirror
    # and from paid invoices to the account/reserve movement used for settlement.
    parcel_ids: set[str] = set()
    for card in data.get("cartoes") or []:
        if not isinstance(card, dict):
            continue
        card_id = str(card.get("id") or "")
        for parcel in card.get("parcelas") or []:
            if not isinstance(parcel, dict):
                continue
            if parcel.get("id") not in (None, ""):
                parcel_ids.add(str(parcel["id"]))
            fixed_id = parcel.get("despesaFixaId")
            if fixed_id and str(fixed_id) not in fixed_ids:
                issues.append(_issue("parcela_sem_despesa_fixa", "cartoes.parcelas", parcel, "despesaFixaId", "fixas", fixed_id))
            tx_refs = []
            if parcel.get("despesaTransacaoId"):
                tx_refs.append(parcel.get("despesaTransacaoId"))
            if isinstance(parcel.get("despesaTransacaoIds"), list):
                tx_refs.extend(parcel.get("despesaTransacaoIds") or [])
            seen_tx_refs: set[str] = set()
            for tx_id in tx_refs:
                if not tx_id or str(tx_id) in seen_tx_refs:
                    continue
                seen_tx_refs.add(str(tx_id))
                if str(tx_id) not in tx_ids:
                    issues.append(_issue("parcela_sem_transacao_espelho", "cartoes.parcelas", parcel, "despesaTransacaoIds", "transacoes", tx_id))
            sub_id = parcel.get("viaAssinaturaId")
            if sub_id and str(sub_id) not in sub_ids:
                issues.append(_issue("parcela_sem_assinatura", "cartoes.parcelas", parcel, "viaAssinaturaId", "assinaturas", sub_id))
            charge_id = parcel.get("assinaturaCobrancaId")
            if charge_id and str(charge_id) not in charge_ids:
                issues.append(_issue("parcela_sem_cobranca_assinatura", "cartoes.parcelas", parcel, "assinaturaCobrancaId", "assinaturaCobrancas", charge_id))
        for payment in card.get("faturasPagas") or []:
            if not isinstance(payment, dict):
                continue
            account_id = payment.get("accountId")
            if account_id and str(account_id) not in account_ids:
                issues.append(_issue("fatura_paga_sem_conta", "cartoes.faturasPagas", payment, "accountId", "contas", account_id))
            reserve_id = payment.get("reservaId")
            if reserve_id and str(reserve_id) not in reserve_ids:
                issues.append(_issue("fatura_paga_sem_reserva", "cartoes.faturasPagas", payment, "reservaId", "reservas.boxes", reserve_id))
            move_id = payment.get("reservaMoveId")
            if move_id and str(move_id) not in reserve_move_ids:
                issues.append(_issue("fatura_paga_sem_movimento_reserva", "cartoes.faturasPagas", payment, "reservaMoveId", "reservas.moves", move_id))

    # Reverse relations used by the current UI for card-linked expense mirrors.
    for rec in data.get("transacoes") or []:
        if not isinstance(rec, dict):
            continue
        card_id = rec.get("viaCartaoId")
        if card_id and str(card_id) not in card_ids:
            issues.append(_issue("transacao_sem_cartao", "transacoes", rec, "viaCartaoId", "cartoes", card_id))
        parcel_id = rec.get("viaParcelaId")
        if parcel_id and str(parcel_id) not in parcel_ids:
            issues.append(_issue("transacao_sem_parcela", "transacoes", rec, "viaParcelaId", "cartoes.parcelas", parcel_id))
    for rec in data.get("fixas") or []:
        if not isinstance(rec, dict):
            continue
        card_id = rec.get("viaCartaoId")
        if card_id and str(card_id) not in card_ids:
            issues.append(_issue("fixa_sem_cartao", "fixas", rec, "viaCartaoId", "cartoes", card_id))
        parcel_id = rec.get("viaParcelaId")
        if parcel_id and str(parcel_id) not in parcel_ids:
            issues.append(_issue("fixa_sem_parcela", "fixas", rec, "viaParcelaId", "cartoes.parcelas", parcel_id))

    # Reserva reminders are bidirectional in the 7.12.6 UI.
    for rec in data.get("agenda") or []:
        if isinstance(rec, dict) and rec.get("reservaId") and str(rec["reservaId"]) not in reserve_ids:
            issues.append(_issue("lembrete_sem_reserva", "agenda", rec, "reservaId", "reservas.boxes", rec["reservaId"]))

    for rec in data.get("assinaturaCobrancas") or []:
        if not isinstance(rec, dict):
            continue
        if rec.get("parcelaId") and str(rec["parcelaId"]) not in parcel_ids:
            issues.append(_issue("cobranca_sem_parcela", "assinaturaCobrancas", rec, "parcelaId", "cartoes.parcelas", rec["parcelaId"]))
        if rec.get("transacaoId") and str(rec["transacaoId"]) not in tx_ids:
            issues.append(_issue("cobranca_sem_transacao", "assinaturaCobrancas", rec, "transacaoId", "transacoes", rec["transacaoId"]))
        if rec.get("accountId") and str(rec["accountId"]) not in account_ids:
            issues.append(_issue("cobranca_sem_conta", "assinaturaCobrancas", rec, "accountId", "contas", rec["accountId"]))
        if rec.get("cartaoId") and str(rec["cartaoId"]) not in card_ids:
            issues.append(_issue("cobranca_sem_cartao", "assinaturaCobrancas", rec, "cartaoId", "cartoes", rec["cartaoId"]))
        if rec.get("reservaId") and str(rec["reservaId"]) not in reserve_ids:
            issues.append(_issue("cobranca_sem_reserva", "assinaturaCobrancas", rec, "reservaId", "reservas.boxes", rec["reservaId"]))

    for rec in data.get("refunds") or []:
        if not isinstance(rec, dict):
            continue
        if rec.get("cardId") and str(rec["cardId"]) not in card_ids:
            issues.append(_issue("refund_sem_cartao", "refunds", rec, "cardId", "cartoes", rec["cardId"]))
        if rec.get("purchaseId") and str(rec["purchaseId"]) not in parcel_ids:
            issues.append(_issue("refund_sem_compra", "refunds", rec, "purchaseId", "cartoes.parcelas", rec["purchaseId"]))
        if rec.get("reserveBoxId") and str(rec["reserveBoxId"]) not in reserve_ids:
            issues.append(_issue("refund_sem_reserva", "refunds", rec, "reserveBoxId", "reservas.boxes", rec["reserveBoxId"]))

    for rec in data.get("estornos") or []:
        if not isinstance(rec, dict):
            continue
        if rec.get("tipo") == "fixa" and rec.get("refId") and str(rec["refId"]) not in fixed_ids:
            # Audit-only log: fixed expense may have been intentionally deleted later.
            issues.append(_issue("estorno_sem_despesa_fixa", "estornos", rec, "refId", "fixas", rec["refId"]))
        if rec.get("reservaId") and str(rec["reservaId"]) not in reserve_ids:
            issues.append(_issue("estorno_sem_reserva", "estornos", rec, "reservaId", "reservas.boxes", rec["reservaId"]))

    counts = {"error": 0, "warning": 0}
    for item in issues:
        counts[item["severity"]] = counts.get(item["severity"], 0) + 1
    return {"valid": counts.get("error", 0) == 0, "counts": counts, "issues": issues}


def _reference_issue_signature(issue: Dict[str, Any]) -> tuple[str, str, str, str, str, str]:
    return tuple(str(issue.get(k) or "") for k in ("kind", "sourceCollection", "sourceId", "field", "refCollection", "refId"))


def newly_introduced_reference_issues(before: Dict[str, Any], after: Dict[str, Any]) -> list[Dict[str, Any]]:
    before_report = build_reference_integrity_report(before)
    after_report = build_reference_integrity_report(after)
    existing = {_reference_issue_signature(x) for x in before_report["issues"]}
    return [x for x in after_report["issues"] if _reference_issue_signature(x) not in existing]


def _new_reference_issue_covered_by_tombstone(before: Dict[str, Any], after: Dict[str, Any], issue: Dict[str, Any]) -> bool:
    """Allow a newly dangling historical reference only when the referenced entity
    was explicitly deleted in the same payload with a NEW tombstone. Nested
    pseudo-collections (for example cartoes.parcelas) have no sync tombstone key
    and therefore can never use this escape hatch.
    """
    ref_collection = str(issue.get("refCollection") or "")
    valid_keys = {collection_path_key(path) for path in SYNCABLE_COLLECTION_PATHS}
    if ref_collection not in valid_keys:
        return False
    ref_id = str(issue.get("refId") or "")
    if not ref_id:
        return False
    before_tombs = _sync_tombstones_at(before, ref_collection)
    after_tombs = _sync_tombstones_at(after, ref_collection)
    return ref_id in after_tombs and ref_id not in before_tombs


def uncovered_new_reference_issues(before: Dict[str, Any], after: Dict[str, Any]) -> tuple[list[Dict[str, Any]], list[Dict[str, Any]]]:
    introduced = newly_introduced_reference_issues(before, after)
    covered, blocked = [], []
    for issue in introduced:
        (covered if _new_reference_issue_covered_by_tombstone(before, after, issue) else blocked).append(issue)
    return blocked, covered


# Direct port of the critical collection guard in Borion 7.12.6
# core/01d-data-guard.js. A whole-profile save is allowed to be flexible, but it
# may not suddenly erase a critical collection unless the current payload carries
# NEW sync tombstones proving which exact IDs were intentionally removed.
CRITICAL_DATA_GUARD_PATHS = (
    ("transacoes",), ("fixas",), ("fixaPagamentos",), ("liquidez",), ("bens",),
    ("contas",), ("cartoes",), ("boletos",), ("transferencias",), ("agenda",),
    ("metas",), ("assinaturas",), ("investimentos", "emCaixa"),
    ("investimentos", "ativos"), ("cheques", "items"),
)


def critical_profile_counts(data: Dict[str, Any]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for path in CRITICAL_DATA_GUARD_PATHS:
        value = path_get(data, path)
        counts[collection_path_key(path)] = len(value) if isinstance(value, list) else 0
    counts["__total"] = sum(counts.values())
    return counts


def detect_suspicious_profile_drop(before: Dict[str, Any], after: Dict[str, Any], *, drop_ratio: float = 0.4, min_for_ratio: int = 5) -> list[Dict[str, Any]]:
    b, a = critical_profile_counts(before), critical_profile_counts(after)
    reasons: list[Dict[str, Any]] = []
    for path in CRITICAL_DATA_GUARD_PATHS:
        key = collection_path_key(path)
        old, new = int(b.get(key, 0)), int(a.get(key, 0))
        if old > 0 and new == 0:
            reasons.append({"key": key, "before": old, "after": new, "kind": "zeroed"})
        elif old >= min_for_ratio and new < old * (1 - drop_ratio):
            reasons.append({"key": key, "before": old, "after": new, "kind": "large-drop"})
    return reasons


def _sync_tombstones_at(data: Dict[str, Any], key: str) -> Dict[str, Any]:
    meta = data.get("__syncMeta") if isinstance(data, dict) else None
    tombstones = meta.get("tombstones") if isinstance(meta, dict) else None
    value = tombstones.get(key) if isinstance(tombstones, dict) else None
    return value if isinstance(value, dict) else {}


def _record_ids_at(data: Dict[str, Any], path: tuple[str, ...]) -> set[str]:
    value = path_get(data, path)
    return _entity_ids(value)


def suspicious_drop_covered_by_new_tombstones(before: Dict[str, Any], after: Dict[str, Any], reasons: list[Dict[str, Any]]) -> bool:
    if not reasons:
        return True
    path_by_key = {collection_path_key(path): path for path in CRITICAL_DATA_GUARD_PATHS}
    for reason in reasons:
        key = str(reason.get("key") or "")
        path = path_by_key.get(key)
        if path is None:
            return False
        before_ids = _record_ids_at(before, path)
        after_ids = _record_ids_at(after, path)
        removed = before_ids - after_ids
        required = max(0, int(reason.get("before") or 0) - int(reason.get("after") or 0))
        if len(removed) < required:
            return False
        before_tombs = _sync_tombstones_at(before, key)
        after_tombs = _sync_tombstones_at(after, key)
        covered = 0
        for entity_id in removed:
            if entity_id in after_tombs and entity_id not in before_tombs:
                covered += 1
        if covered < required:
            return False
    return True


def record_sync_tombstone(data: Dict[str, Any], collection_key: str, entity_id: str, *, reason: str = "desktop_compound_delete") -> Dict[str, Any]:
    """Add a NEW canonical sync tombstone without deleting legacy tombstones.

    Borion 7.12.6 Data Guard treats explicit tombstones as proof that a large drop
    was intentional. Compound Desktop mutations use the same contract so deleting
    many entities atomically cannot be confused with a truncated UI payload.
    """
    if not isinstance(data, dict):
        raise ValidationError("Profile data must be an object")
    valid = {collection_path_key(path) for path in SYNCABLE_COLLECTION_PATHS}
    key = str(collection_key)
    if key not in valid:
        raise ValidationError(f"Unsupported tombstone collection: {key}")
    eid = str(entity_id or "").strip()
    if not eid:
        raise ValidationError("Tombstone entity id is required")
    meta = data.get("__syncMeta")
    if not isinstance(meta, dict):
        meta = {}
        data["__syncMeta"] = meta
    tombstones = meta.get("tombstones")
    if not isinstance(tombstones, dict):
        tombstones = {}
        meta["tombstones"] = tombstones
    collection = tombstones.get(key)
    if not isinstance(collection, dict):
        collection = {}
        tombstones[key] = collection
    marker = {
        "entityId": eid,
        "collection": key,
        "deletedAt": int(time.time() * 1000),
        "reason": str(reason or "desktop_compound_delete"),
        "source": "desktop",
    }
    collection[eid] = marker
    return marker


class BorionError(RuntimeError):
    pass


class ValidationError(BorionError):
    pass


class ConflictError(BorionError):
    """Optimistic-concurrency conflict. Never overwrite newer profile state."""
    pass


class IntegrityError(BorionError):
    pass


def canonical_json(value: Any) -> str:
    """Serialize Borion state deterministically and require strict UTF-8 JSON."""
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        # Python strings may contain isolated UTF-16 surrogate code points even
        # though they cannot be encoded as valid UTF-8. The native contract is
        # UTF-8 only, so reject those before they reach SQLite/stdout/hashes.
        text.encode("utf-8", "strict")
        return text
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise ValidationError(f"Value is not canonical JSON: {exc}") from exc


def strict_json_loads(raw: str | bytes, *, label: str = "JSON", error_cls: type[Exception] = ValidationError) -> Any:
    """Parse deterministic standards JSON; reject non-finite numbers and duplicate object keys."""
    def reject_constant(token: str) -> None:
        raise error_cls(f"{label} contains non-finite number token: {token}")

    def reject_duplicate_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise error_cls(f"{label} contains duplicate object key: {key}")
            result[key] = value
        return result

    try:
        value = json.loads(raw, parse_constant=reject_constant, object_pairs_hook=reject_duplicate_keys)
        stack = [(value, 0)]
        while stack:
            item, depth = stack.pop()
            if depth > 128:
                raise error_cls(f"{label} exceeds maximum nesting depth 128")
            if isinstance(item, str):
                try:
                    item.encode("utf-8", "strict")
                except UnicodeEncodeError as exc:
                    raise error_cls(f"{label} contains invalid Unicode surrogate code point") from exc
            elif isinstance(item, float):
                if not math.isfinite(item):
                    raise error_cls(f"{label} contains non-finite numeric value")
            elif isinstance(item, dict):
                for key, child in item.items():
                    stack.append((key, depth + 1))
                    stack.append((child, depth + 1))
            elif isinstance(item, list):
                for child in item:
                    stack.append((child, depth + 1))
        return value
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise error_cls(f"{label} is invalid JSON: {exc}") from exc


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def stream_zip_member_to_file(
    archive: zipfile.ZipFile, member: str, destination: os.PathLike | str, *, chunk_size: int = 1024 * 1024
) -> Dict[str, Any]:
    """Extract one ZIP member without materializing it in RAM, hashing as it streams."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    total = 0
    with archive.open(member, "r") as src, destination.open("wb") as dst:
        while True:
            chunk = src.read(chunk_size)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_SINGLE_FILE:
                raise ValidationError("Archive member too large while streaming")
            h.update(chunk)
            dst.write(chunk)
        dst.flush()
        os.fsync(dst.fileno())
    return {"sha256": h.hexdigest(), "size": total}


def _path_identity(path: os.PathLike | str) -> str:
    # normcase matters on Windows; realpath/resolution also catches symlink aliases.
    return os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(path))))


def assert_archive_destination_safe(destination: os.PathLike | str, protected_paths: Iterable[os.PathLike | str]) -> None:
    target = _path_identity(destination)
    for protected in protected_paths:
        if target == _path_identity(protected):
            raise ValidationError("Backup destination collides with a protected database/source path")


def ensure_free_space(path: os.PathLike | str, required_bytes: int, *, operation: str = "critical operation") -> Dict[str, int]:
    target = Path(path)
    probe = target if target.is_dir() else target.parent
    probe.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(probe)
    required = max(0, int(required_bytes))
    if int(usage.free) < required:
        raise IntegrityError(f"Insufficient disk space for {operation}: need {required} bytes, have {int(usage.free)}")
    return {"required": required, "free": int(usage.free), "total": int(usage.total)}


def money_to_cents(value: Any) -> int:
    # The web app stores BRL as numbers. Import through text to avoid binary-float drift.
    from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        raise ValidationError("Invalid monetary value: boolean")
    try:
        d = Decimal(str(value))
        if not d.is_finite():
            raise InvalidOperation
        d = d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return int(d * 100)
    except (InvalidOperation, ValueError, TypeError, OverflowError) as exc:
        raise ValidationError(f"Invalid monetary value: {value!r}") from exc


def _safe_id(prefix: str, value: Any, index: int) -> str:
    raw = str(value or "").strip()
    return raw or f"legacy_{prefix}_{index}"


SCHEMA_SQL = r"""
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
"""


DERIVED_INDEX_FINGERPRINT_VERSION = 1
BACKUP_INTEGRITY_POLICY_VERSION = 2
DERIVED_INDEX_TABLE_ORDERS: Dict[str, str] = {
    "transactions": "id",
    "accounts": "id",
    "cards": "id",
    "fixed_expenses": "id",
    "agenda": "id",
    "notes": "id",
    "reserve_boxes": "id",
    "reserve_moves": "id",
    "tags": "id",
    "normalized_entities": "collection_path,id",
    "reference_issues": "issue_key",
}


def _derived_index_meta_key(profile_id: str) -> str:
    return f"derived_index_fingerprint:{profile_id}"


def compute_derived_index_fingerprint_conn(conn: sqlite3.Connection, profile_id: str) -> str:
    """Fingerprint every query/audit index row for one profile deterministically."""
    pid = str(profile_id)
    payload: Dict[str, Any] = {}
    for table, order_by in DERIVED_INDEX_TABLE_ORDERS.items():
        columns = [str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})")]
        if not columns:
            raise IntegrityError(f"Derived index table missing: {table}")
        rows = [list(r) for r in conn.execute(
            f"SELECT * FROM {table} WHERE profile_id=? ORDER BY {order_by}", (pid,)
        )]
        payload[table] = {"columns": columns, "rows": rows}
    return sha256_bytes(canonical_json(payload).encode("utf-8"))


def read_derived_index_fingerprint_meta_conn(conn: sqlite3.Connection, profile_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT value_json FROM app_meta WHERE key=?", (_derived_index_meta_key(str(profile_id)),)).fetchone()
    if row is None:
        return None
    value = strict_json_loads(str(row[0]), label=f"Derived index fingerprint metadata {profile_id}", error_cls=IntegrityError)
    if not isinstance(value, dict):
        raise IntegrityError(f"Derived index fingerprint metadata is invalid: {profile_id}")
    return value


def _wal_checksum_bytes(data: bytes, byte_order: str, seed: tuple[int, int] = (0, 0)) -> tuple[int, int]:
    """SQLite WAL rolling checksum over an even number of 32-bit words."""
    if len(data) % 8:
        raise IntegrityError("WAL checksum input is not aligned to 8 bytes")
    s1, s2 = int(seed[0]) & 0xFFFFFFFF, int(seed[1]) & 0xFFFFFFFF
    for offset in range(0, len(data), 8):
        w1 = int.from_bytes(data[offset:offset + 4], byte_order)
        w2 = int.from_bytes(data[offset + 4:offset + 8], byte_order)
        s1 = (s1 + w1 + s2) & 0xFFFFFFFF
        s2 = (s2 + w2 + s1) & 0xFFFFFFFF
    return s1, s2


def validate_existing_wal_structure(database_path: os.PathLike | str) -> None:
    """Fail closed if a pre-existing SQLite WAL is structurally/checksum invalid.

    SQLite intentionally stops scanning at the first invalid WAL frame. For a
    finance database that can make a damaged latest commit look like an older valid
    database. The Desktop preflight instead preserves the WAL untouched and blocks
    startup so recovery can be explicit.
    """
    db = Path(database_path)
    wal = Path(str(db) + "-wal")
    if not wal.exists() or wal.stat().st_size == 0:
        return
    size = wal.stat().st_size
    if size < 32:
        raise IntegrityError(f"Existing WAL is truncated ({size} bytes)")
    with wal.open("rb") as f:
        header = f.read(32)
        if len(header) != 32:
            raise IntegrityError("Existing WAL header is truncated")
        magic = struct.unpack(">I", header[0:4])[0]
        if magic not in (0x377F0682, 0x377F0683):
            raise IntegrityError("Existing WAL header is invalid; refusing to ignore possible committed data")
        wal_version = struct.unpack(">I", header[4:8])[0]
        if wal_version != 3007000:
            raise IntegrityError(f"Unsupported SQLite WAL format version: {wal_version}")
        page_size = struct.unpack(">I", header[8:12])[0]
        if page_size == 1:
            page_size = 65536
        if page_size < 512 or page_size > 65536 or (page_size & (page_size - 1)) != 0:
            raise IntegrityError(f"Existing WAL page size is invalid: {page_size}")
        frame_size = 24 + page_size
        if (size - 32) % frame_size != 0:
            raise IntegrityError("Existing WAL has a truncated frame; refusing startup")

        # Magic 0x377f0682 means checksum words are little-endian; 0x...683 big-endian.
        checksum_order = "little" if magic == 0x377F0682 else "big"
        expected_header_checksum = _wal_checksum_bytes(header[:24], checksum_order)
        stored_header_checksum = struct.unpack(">II", header[24:32])
        if expected_header_checksum != stored_header_checksum:
            raise IntegrityError("Existing WAL header checksum is invalid")
        rolling = stored_header_checksum
        salts = header[16:24]
        frame_count = (size - 32) // frame_size
        for frame_index in range(frame_count):
            frame_header = f.read(24)
            page = f.read(page_size)
            if len(frame_header) != 24 or len(page) != page_size:
                raise IntegrityError(f"Existing WAL frame {frame_index + 1} is truncated")
            page_number = struct.unpack(">I", frame_header[:4])[0]
            if page_number == 0:
                raise IntegrityError(f"Existing WAL frame {frame_index + 1} has invalid page number 0")
            if frame_header[8:16] != salts:
                raise IntegrityError(f"Existing WAL frame {frame_index + 1} salt mismatch")
            expected = _wal_checksum_bytes(frame_header[:8] + page, checksum_order, rolling)
            stored = struct.unpack(">II", frame_header[16:24])
            if expected != stored:
                raise IntegrityError(f"Existing WAL frame {frame_index + 1} checksum mismatch")
            rolling = stored


@dataclass
class ImportReport:
    profiles: int
    transactions: int
    accounts: int
    cards: int
    fixed_expenses: int
    agenda: int
    notes: int
    reserve_boxes: int
    reserve_moves: int
    tags: int
    normalized_entities: int
    collection_counts: Dict[str, int]


class BorionDatabase:
    def __init__(self, path: os.PathLike | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        validate_existing_wal_structure(self.path)
        self.conn: sqlite3.Connection
        try:
            self.conn = sqlite3.connect(self.path)
            self.conn.row_factory = sqlite3.Row
            self._configure()
            self._migrate()
            self._verify_startup_state()
            quick = self.conn.execute("PRAGMA quick_check").fetchone()
            if not quick or str(quick[0]) != "ok":
                raise IntegrityError(f"SQLite quick_check failed at startup: {quick[0] if quick else 'unknown'}")
            fk = list(self.conn.execute("PRAGMA foreign_key_check"))
            if fk:
                first = fk[0]
                raise IntegrityError(f"SQLite foreign_key_check failed at startup: table={first[0]} rowid={first[1]}")
        except BorionError:
            if hasattr(self, "conn"):
                self.conn.close()
            raise
        except sqlite3.DatabaseError as exc:
            if hasattr(self, "conn"):
                self.conn.close()
            raise IntegrityError(f"SQLite database could not be opened safely: {exc}") from exc

    def _configure(self) -> None:
        c = self.conn
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA busy_timeout=5000")
        c.execute("PRAGMA temp_store=MEMORY")

    def _migrate(self) -> None:
        # Refuse to open a database created by a newer core. Downgrading a finance
        # database silently is more dangerous than refusing startup.
        has_migrations = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if has_migrations:
            row = self.conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            current = int(row[0] or 0)
            if current > SCHEMA_VERSION:
                raise ValidationError(f"Database schema {current} is newer than supported schema {SCHEMA_VERSION}")
        with self.conn:
            self.conn.executescript(SCHEMA_SQL)
            # v4: optimistic-concurrency revision per canonical profile payload.
            # v5 adds only a derived reference-issue index; canonical payloads are not rewritten.
            # v6 adds an append-only compound-operation audit table; canonical payloads are not rewritten.
            # Existing v3/v4/v5 checkpoints are upgraded in place without rewriting data.
            payload_cols = {str(r[1]) for r in self.conn.execute("PRAGMA table_info(profile_payloads)")}
            if "revision" not in payload_cols:
                self.conn.execute("ALTER TABLE profile_payloads ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
            self.conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version,applied_at) VALUES(?,?)",
                (SCHEMA_VERSION, int(time.time() * 1000)),
            )

    def _verify_startup_state(self) -> Dict[str, Any]:
        """Fail closed on canonical corruption; rebuild only derived indexes.

        Canonical profile payload hashes are financial authority during this
        prototype. Derived query indexes may be reconstructed losslessly from that
        payload, so count drift is repaired without changing revision/raw JSON.
        """
        profile_rows = list(self.conn.execute("SELECT id,raw_json FROM profiles ORDER BY id"))
        payload_ids = {str(r[0]) for r in self.conn.execute("SELECT profile_id FROM profile_payloads")}
        profile_ids = {str(r[0]) for r in profile_rows}
        if profile_ids != payload_ids:
            raise IntegrityError(f"Profile/payload set mismatch: profiles={sorted(profile_ids)} payloads={sorted(payload_ids)}")
        repaired: list[str] = []
        startup_payloads: Dict[str, Dict[str, Any]] = {}
        for row in profile_rows:
            pid = str(row[0])
            raw_profile = str(row[1])
            profile_obj = strict_json_loads(raw_profile, label=f"Profile metadata JSON for {pid}", error_cls=IntegrityError)
            if not isinstance(profile_obj, dict) or str(profile_obj.get("id") or "") != pid:
                raise IntegrityError(f"Profile metadata id mismatch: {pid}")
            if canonical_json(profile_obj) != raw_profile:
                raise IntegrityError(f"Profile metadata JSON is not canonical: {pid}")
            data = self.load_profile_data(pid)  # verifies canonical SHA-256
            startup_payloads[pid] = data
            # Startup needs counts only. collection_inventory() also computes several
            # cryptographic hashes per collection and would put avoidable O(n) hashing
            # work in front of the first render. Heavy fingerprints stay in health/backup.
            expected_by_collection = {
                collection_path_key(path): (len(value) if isinstance((value := path_get(data, path)), list) else 0)
                for path in SYNCABLE_COLLECTION_PATHS
            }
            actual_by_collection = {str(r[0]): int(r[1]) for r in self.conn.execute(
                "SELECT collection_path,COUNT(*) FROM normalized_entities WHERE profile_id=? GROUP BY collection_path", (pid,)
            )}
            expected_total = sum(expected_by_collection.values())
            actual_total = sum(actual_by_collection.values())
            specialized_expected = {
                "transactions": len(data.get("transacoes") or []),
                "accounts": len(data.get("contas") or []),
                "cards": len(data.get("cartoes") or []),
                "fixed_expenses": len(data.get("fixas") or []),
                "agenda": len(data.get("agenda") or []),
                "reserve_boxes": len((data.get("reservas") or {}).get("boxes") or []) if isinstance(data.get("reservas"), dict) else 0,
                "reserve_moves": len((data.get("reservas") or {}).get("moves") or []) if isinstance(data.get("reservas"), dict) else 0,
                "tags": len(data.get("tags") or []),
                "notes": len((data.get("notes") or {}).get("items") or []) if isinstance(data.get("notes"), dict) else 0,
            }
            specialized_actual = {table: int(self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE profile_id=?", (pid,)).fetchone()[0]) for table in specialized_expected}
            needs_rebuild = expected_total != actual_total or any(actual_by_collection.get(k, 0) != v for k, v in expected_by_collection.items()) or specialized_expected != specialized_actual
            if needs_rebuild:
                with self.conn:
                    self._reindex_profile(pid, data)
                repaired.append(pid)
        if repaired:
            with self.conn:
                self._meta_set("lastIndexRepair", {"at": int(time.time() * 1000), "profiles": repaired, "reason": "startup_derived_index_drift"})
        # Keep the already SHA-verified/parsed payloads for exactly the first account
        # snapshot. This removes duplicate JSON parsing during Desktop bootstrap. The
        # cache is usable only if neither this connection nor any external connection
        # changed SQLite since verification; it is consumed once and never authority.
        self._startup_payload_cache = startup_payloads
        self._startup_cache_total_changes = int(self.conn.total_changes)
        self._startup_cache_data_version = int(self.conn.execute("PRAGMA data_version").fetchone()[0])
        return {"profiles": len(profile_rows), "repaired": repaired}

    def _record_derived_index_fingerprint(self, profile_id: str) -> Dict[str, Any]:
        pid = str(profile_id)
        row = self.conn.execute("SELECT sha256 FROM profile_payloads WHERE profile_id=?", (pid,)).fetchone()
        if row is None:
            raise ValidationError(f"Unknown profile: {pid}")
        meta = {
            "version": DERIVED_INDEX_FINGERPRINT_VERSION,
            "payloadSha256": str(row[0]),
            "derivedSha256": compute_derived_index_fingerprint_conn(self.conn, pid),
            "recordedAt": int(time.time() * 1000),
        }
        self._meta_set(_derived_index_meta_key(pid), meta)
        return meta

    def derived_index_integrity(self, profile_id: Optional[str] = None, *, repair_untracked: bool = False) -> Dict[str, Any]:
        ids = [str(profile_id)] if profile_id is not None else [str(r[0]) for r in self.conn.execute("SELECT id FROM profiles ORDER BY id")]
        items: list[Dict[str, Any]] = []
        for pid in ids:
            payload_row = self.conn.execute("SELECT sha256 FROM profile_payloads WHERE profile_id=?", (pid,)).fetchone()
            if payload_row is None:
                raise ValidationError(f"Unknown profile: {pid}")
            payload_sha = str(payload_row[0])
            meta = read_derived_index_fingerprint_meta_conn(self.conn, pid)
            if meta is None and repair_untracked:
                # Old checkpoints predate index fingerprints. Rebuild only the
                # derived layer from canonical authority once, then begin tracking.
                data = self.load_profile_data(pid)
                with self.conn:
                    self._reindex_profile(pid, data)
                meta = read_derived_index_fingerprint_meta_conn(self.conn, pid)
            actual = compute_derived_index_fingerprint_conn(self.conn, pid)
            tracked = meta is not None
            payload_link_ok = bool(meta) and str(meta.get("payloadSha256") or "") == payload_sha
            derived_ok = bool(meta) and str(meta.get("derivedSha256") or "") == actual
            # Untracked is a migration state, not evidence of corruption. Backups
            # call with repair_untracked=True before they are allowed to proceed.
            ok = (not tracked) or (payload_link_ok and derived_ok)
            items.append({
                "profileId": pid, "tracked": tracked, "ok": ok,
                "payloadLinkOk": payload_link_ok if tracked else None,
                "derivedFingerprintOk": derived_ok if tracked else None,
                "actualDerivedSha256": actual,
                "recordedDerivedSha256": str(meta.get("derivedSha256") or "") if meta else "",
            })
        return {
            "ok": all(x["ok"] for x in items),
            "trackedCount": sum(1 for x in items if x["tracked"]),
            "profileCount": len(items),
            "profiles": items,
        }

    def assert_derived_indexes_intact(self, *, repair_untracked: bool = False) -> Dict[str, Any]:
        report = self.derived_index_integrity(repair_untracked=repair_untracked)
        if not report["ok"]:
            bad = [x["profileId"] for x in report["profiles"] if not x["ok"]]
            raise IntegrityError(f"Derived SQLite index fingerprint mismatch: {', '.join(bad)}")
        if repair_untracked and report["trackedCount"] != report["profileCount"]:
            # Re-read after any one-time rebuild to make the postcondition explicit.
            report = self.derived_index_integrity()
            if report["trackedCount"] != report["profileCount"] or not report["ok"]:
                raise IntegrityError("Derived SQLite indexes could not be fully fingerprinted")
        return report

    def close(self) -> None:
        self.conn.close()

    def integrity_check(self) -> str:
        row = self.conn.execute("PRAGMA integrity_check").fetchone()
        return str(row[0]) if row else "unknown"

    def health_report(self) -> Dict[str, Any]:
        """Return a read-only, non-sensitive structural health summary.

        The report intentionally contains counts/hashes/revisions rather than
        financial values or entity payloads, so it is safe to expose through a
        diagnostics UI without turning logs into a copy of the user's finances.
        """
        integrity = self.integrity_check()
        foreign_key_issues = list(self.conn.execute("PRAGMA foreign_key_check"))
        schema_row = self.conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        schema_version = int(schema_row[0] or 0) if schema_row else 0
        derived_report = self.derived_index_integrity()
        derived_by_profile = {x["profileId"]: x for x in derived_report["profiles"]}
        profiles: list[Dict[str, Any]] = []
        canonical_ok = True
        for row in self.conn.execute(
            "SELECT p.id,pp.revision,pp.sha256,pp.raw_json FROM profiles p JOIN profile_payloads pp ON pp.profile_id=p.id ORDER BY p.id"
        ):
            pid = str(row[0]); revision = int(row[1] or 0); expected_sha = str(row[2] or ''); raw = str(row[3] or '')
            actual_sha = sha256_bytes(raw.encode("utf-8"))
            hash_ok = actual_sha == expected_sha
            canonical_ok = canonical_ok and hash_ok
            normalized_count = int(self.conn.execute(
                "SELECT COUNT(*) FROM normalized_entities WHERE profile_id=?", (pid,)
            ).fetchone()[0])
            ref_counts = {
                str(r[0]): int(r[1]) for r in self.conn.execute(
                    "SELECT severity,COUNT(*) FROM reference_issues WHERE profile_id=? GROUP BY severity", (pid,)
                )
            }
            derived = derived_by_profile.get(pid) or {"tracked": False, "ok": True}
            profiles.append({
                "profileId": pid,
                "revision": revision,
                "canonicalSha256": expected_sha,
                "canonicalHashOk": hash_ok,
                "normalizedEntities": normalized_count,
                "derivedIndexTracked": bool(derived.get("tracked")),
                "derivedIndexOk": bool(derived.get("ok")),
                "referenceIssues": {"error": ref_counts.get("error", 0), "warning": ref_counts.get("warning", 0)},
            })
        return {
            "ok": integrity == "ok" and not foreign_key_issues and canonical_ok and derived_report["ok"] and schema_version == SCHEMA_VERSION,
            "schemaVersion": schema_version,
            "expectedSchemaVersion": SCHEMA_VERSION,
            "integrityCheck": integrity,
            "foreignKeyIssueCount": len(foreign_key_issues),
            "profileCount": len(profiles),
            "profiles": profiles,
            "derivedIndexIntegrity": {
                "ok": derived_report["ok"],
                "trackedCount": derived_report["trackedCount"],
                "profileCount": derived_report["profileCount"],
            },
            "compoundOperationCount": int(self.conn.execute("SELECT COUNT(*) FROM compound_operations").fetchone()[0]),
            "entityTombstoneCount": int(self.conn.execute("SELECT COUNT(*) FROM entity_tombstones").fetchone()[0]),
            "profileTombstoneCount": int(self.conn.execute("SELECT COUNT(*) FROM profile_tombstones").fetchone()[0]),
        }

    def _meta_set(self, key: str, value: Any) -> None:
        self.conn.execute(
            "INSERT INTO app_meta(key,value_json) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
            (key, canonical_json(value)),
        )

    def _meta_get(self, key: str, default: Any = None) -> Any:
        row = self.conn.execute("SELECT value_json FROM app_meta WHERE key=?", (key,)).fetchone()
        if row is None:
            return default
        raw = str(row[0])
        value = strict_json_loads(raw, label=f"app_meta[{key}]", error_cls=IntegrityError)
        if canonical_json(value) != raw:
            raise IntegrityError(f"app_meta[{key}] is not canonical JSON")
        return value

    @staticmethod
    def validate_legacy_backup(payload: Dict[str, Any]) -> None:
        if not isinstance(payload, dict):
            raise ValidationError("Backup root must be an object")
        if payload.get("type") != BORION_ACCOUNT_BACKUP_TYPE:
            raise ValidationError("Unsupported backup type")
        if not isinstance(payload.get("profiles"), list) or not payload["profiles"]:
            raise ValidationError("Backup has no profiles")
        dbp = payload.get("dataByProfile")
        if not isinstance(dbp, dict):
            raise ValidationError("dataByProfile is missing")
        ids = []
        for p in payload["profiles"]:
            if not isinstance(p, dict) or p.get("id") is None:
                raise ValidationError("Profile without id")
            pid = str(p["id"])
            ids.append(pid)
            if pid not in dbp:
                raise ValidationError(f"Profile data missing: {pid}")
            if not isinstance(dbp[pid], dict):
                raise ValidationError(f"Invalid profile data: {pid}")
        if len(ids) != len(set(ids)):
            raise ValidationError("Duplicate profile id")

    def safe_import_legacy_json(
        self, payload: Dict[str, Any], backup_dir: os.PathLike | str,
        failure_injector: Optional[Callable[[str], None]] = None
    ) -> Dict[str, Any]:
        """Destructive account import guarded by a verified pre-import .borion snapshot."""
        preview = build_legacy_import_preview(payload)
        backup_root = Path(backup_dir)
        backup_root.mkdir(parents=True, exist_ok=True)
        stamp = int(time.time() * 1000)
        pre = backup_root / f"pre-import-{stamp}-{uuid.uuid4().hex[:8]}.borion"
        self.create_borion_backup(pre, backup_type="pre-import")
        validate_borion_archive(pre)
        try:
            result = self.import_legacy_json(payload, failure_injector=failure_injector)
        except Exception:
            # The import itself is transactional, so the current database should
            # already be unchanged. Keep the verified snapshot as an additional
            # recovery point instead of deleting evidence after a failed import.
            raise
        result["preImportBackup"] = str(pre)
        result["preview"] = preview
        return result

    def import_legacy_json(self, payload: Dict[str, Any], failure_injector: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
        """Detect, preview, normalize and atomically import a supported legacy JSON."""
        preview = build_legacy_import_preview(payload)
        normalized, info = normalize_legacy_json(payload)
        report = self.import_legacy_backup(normalized, failure_injector=failure_injector)
        with self.conn:
            self._meta_set("source_json_format", info.get("format"))
            self._meta_set("source_json_version", info.get("version"))
            self._meta_set("source_json_app_version", info.get("appVersion"))
        exported = self.export_legacy_snapshot()
        comparison = compare_legacy_roundtrip(normalized, exported)
        if not comparison["ok"]:
            raise IntegrityError("Legacy import round-trip comparison failed")
        return {"preview": preview, "report": report, "roundtrip": comparison}

    def import_legacy_backup(self, payload: Dict[str, Any], failure_injector: Optional[Callable[[str], None]] = None) -> ImportReport:
        self.validate_legacy_backup(payload)
        counts = {k: 0 for k in ["transactions","accounts","cards","fixed_expenses","agenda","notes","reserve_boxes","reserve_moves","tags"]}
        collection_counts = {collection_path_key(path): 0 for path in SYNCABLE_COLLECTION_PATHS}
        normalized_entities = 0

        def failpoint(name: str) -> None:
            if failure_injector is not None:
                failure_injector(name)

        # One atomic account import. Any exception rolls back the complete migration.
        with self.conn:
            self.conn.execute("DELETE FROM profiles")
            # These audit/recovery tables intentionally have no FK to profiles so
            # deleted-profile evidence can outlive its canonical row. A destructive
            # account import is a different authority generation, though: carrying
            # old tombstones/audit into the imported account would contaminate it.
            # The verified pre-import .borion is the recovery authority for the
            # previous generation, so clear these tables atomically with the import.
            self.conn.execute("DELETE FROM entity_tombstones")
            # Profile tombstones are durable recovery evidence pointing to a
            # verified pre-delete .borion and intentionally survive account
            # imports. They are hidden from the recoverable list if that profile
            # exists again.
            self.conn.execute("DELETE FROM compound_operations")
            self.conn.execute("DELETE FROM app_meta")
            failpoint("after_clear")
            self._meta_set("legacy_wrapper", {k: copy.deepcopy(v) for k, v in payload.items() if k not in ("profiles", "dataByProfile", "config", "__syncMeta640")})
            self._meta_set("config", copy.deepcopy(payload.get("config") or {}))
            self._meta_set("sync_meta", copy.deepcopy(payload.get("__syncMeta640") or {}))
            self._meta_set("source_backup_schema", payload.get("backupSchema"))
            self._meta_set("source_app_version", payload.get("appVersion"))

            for profile in payload["profiles"]:
                pid = str(profile["id"])
                self.conn.execute(
                    "INSERT INTO profiles(id,name,email,cloud,created_at,updated_at,raw_json) VALUES(?,?,?,?,?,?,?)",
                    (
                        pid,
                        str(profile.get("name") or ""),
                        str(profile.get("email") or ""),
                        1 if profile.get("cloud") else 0,
                        profile.get("createdAt"),
                        profile.get("updatedAt"),
                        canonical_json(profile),
                    ),
                )
                data = copy.deepcopy(payload["dataByProfile"][pid])
                self._replace_profile_payload(pid, data)
                c = self._reindex_profile(pid, data)
                for k, v in c.items():
                    if k in counts:
                        counts[k] += v
                inv = collection_inventory(data)
                for key, details in inv.items():
                    collection_counts[key] += int(details["count"])
                normalized_entities += c.get("normalized_entities", 0)
                failpoint(f"after_profile:{pid}")
            failpoint("before_commit")

        if self.integrity_check() != "ok":
            raise IntegrityError("SQLite integrity_check failed after import")
        return ImportReport(profiles=len(payload["profiles"]), normalized_entities=normalized_entities, collection_counts=collection_counts, **counts)

    def get_profile_revision(self, profile_id: str) -> int:
        row = self.conn.execute("SELECT revision FROM profile_payloads WHERE profile_id=?", (str(profile_id),)).fetchone()
        if row is None:
            raise ValidationError(f"Unknown profile: {profile_id}")
        return int(row[0] or 0)

    def _replace_profile_payload(
        self, profile_id: str, data: Dict[str, Any], *,
        expected_revision: Optional[int] = None, preserve_revision: Optional[int] = None
    ) -> int:
        pid = str(profile_id)
        raw = canonical_json(data)
        digest = sha256_bytes(raw.encode("utf-8"))
        now = int(time.time() * 1000)
        row = self.conn.execute("SELECT revision FROM profile_payloads WHERE profile_id=?", (pid,)).fetchone()
        if row is None:
            if expected_revision not in (None, 0):
                raise ConflictError(f"Profile revision conflict: expected {expected_revision}, profile is new")
            revision = int(preserve_revision if preserve_revision is not None else 1)
            self.conn.execute(
                "INSERT INTO profile_payloads(profile_id,raw_json,sha256,updated_at,revision) VALUES(?,?,?,?,?)",
                (pid, raw, digest, now, revision),
            )
            return revision
        current = int(row[0] or 0)
        if expected_revision is not None and int(expected_revision) != current:
            raise ConflictError(f"Profile revision conflict: expected {expected_revision}, current {current}")
        revision = int(preserve_revision if preserve_revision is not None else current + 1)
        cur = self.conn.execute(
            "UPDATE profile_payloads SET raw_json=?,sha256=?,updated_at=?,revision=? WHERE profile_id=? AND revision=?",
            (raw, digest, now, revision, pid, current),
        )
        if cur.rowcount != 1:
            raise ConflictError("Profile revision changed during save")
        return revision

    def _reindex_profile(self, pid: str, d: Dict[str, Any]) -> Dict[str, int]:
        tables = ["transactions","accounts","cards","fixed_expenses","agenda","notes","reserve_boxes","reserve_moves","tags","normalized_entities"]
        for table in tables:
            self.conn.execute(f"DELETE FROM {table} WHERE profile_id=?", (pid,))
        c = {k: 0 for k in tables}

        for i, x in enumerate(d.get("transacoes") or []):
            if not isinstance(x, dict): continue
            xid = _safe_id("tx", x.get("id"), i)
            self.conn.execute(
                "INSERT INTO transactions(profile_id,id,kind,name,tx_date,category,value_cents,account_id,payment_method,raw_json) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (pid, xid, str(x.get("tipo") or ""), str(x.get("nome") or x.get("descricao") or ""), str(x.get("data") or ""), str(x.get("categoria") or ""), money_to_cents(x.get("valor")), x.get("accountId"), x.get("formaPagamento"), canonical_json(x))
            ); c["transactions"] += 1

        for i, x in enumerate(d.get("contas") or []):
            if not isinstance(x, dict): continue
            xid = _safe_id("account", x.get("id"), i)
            self.conn.execute("INSERT INTO accounts(profile_id,id,name,bank,balance_cents,raw_json) VALUES(?,?,?,?,?,?)",
                              (pid, xid, str(x.get("nome") or x.get("name") or ""), str(x.get("banco") or x.get("bank") or ""), money_to_cents(x.get("saldo", x.get("valor", 0))), canonical_json(x))); c["accounts"] += 1

        for i, x in enumerate(d.get("cartoes") or []):
            if not isinstance(x, dict): continue
            xid = _safe_id("card", x.get("id"), i)
            self.conn.execute("INSERT INTO cards(profile_id,id,name,bank,limit_cents,raw_json) VALUES(?,?,?,?,?,?)",
                              (pid, xid, str(x.get("nome") or x.get("name") or ""), str(x.get("banco") or x.get("bank") or ""), money_to_cents(x.get("limite", x.get("limit", 0))), canonical_json(x))); c["cards"] += 1

        for i, x in enumerate(d.get("fixas") or []):
            if not isinstance(x, dict): continue
            xid = _safe_id("fixed", x.get("id"), i)
            self.conn.execute("INSERT INTO fixed_expenses(profile_id,id,name,category,value_cents,raw_json) VALUES(?,?,?,?,?,?)",
                              (pid, xid, str(x.get("nome") or x.get("descricao") or ""), str(x.get("categoria") or ""), money_to_cents(x.get("valor")), canonical_json(x))); c["fixed_expenses"] += 1

        for i, x in enumerate(d.get("agenda") or []):
            if not isinstance(x, dict): continue
            xid = _safe_id("agenda", x.get("id"), i)
            self.conn.execute("INSERT INTO agenda(profile_id,id,due_date,title,paid,raw_json) VALUES(?,?,?,?,?,?)",
                              (pid, xid, str(x.get("data") or ""), str(x.get("titulo") or ""), 1 if x.get("pago") else 0, canonical_json(x))); c["agenda"] += 1

        notes = d.get("notes") or {}
        for i, x in enumerate(notes.get("items") or [] if isinstance(notes, dict) else []):
            if not isinstance(x, dict): continue
            xid = _safe_id("note", x.get("id"), i)
            self.conn.execute("INSERT INTO notes(profile_id,id,title,updated_at,raw_json) VALUES(?,?,?,?,?)",
                              (pid, xid, str(x.get("title") or ""), int(x.get("updatedAt") or 0), canonical_json(x))); c["notes"] += 1

        reservas = d.get("reservas") or {}
        if isinstance(reservas, dict):
            for i, x in enumerate(reservas.get("boxes") or []):
                if not isinstance(x, dict): continue
                xid = _safe_id("reserve_box", x.get("id"), i)
                self.conn.execute("INSERT INTO reserve_boxes(profile_id,id,name,balance_cents,raw_json) VALUES(?,?,?,?,?)",
                                  (pid, xid, str(x.get("nome") or x.get("name") or ""), money_to_cents(x.get("saldo", x.get("valor", 0))), canonical_json(x))); c["reserve_boxes"] += 1
            for i, x in enumerate(reservas.get("moves") or []):
                if not isinstance(x, dict): continue
                xid = _safe_id("reserve_move", x.get("id"), i)
                self.conn.execute("INSERT INTO reserve_moves(profile_id,id,box_id,move_date,value_cents,raw_json) VALUES(?,?,?,?,?,?)",
                                  (pid, xid, x.get("boxId") or x.get("reservaId"), str(x.get("data") or x.get("date") or ""), money_to_cents(x.get("valor", x.get("value", 0))), canonical_json(x))); c["reserve_moves"] += 1

        for i, x in enumerate(d.get("tags") or []):
            if not isinstance(x, dict): continue
            xid = _safe_id("tag", x.get("id"), i)
            self.conn.execute("INSERT INTO tags(profile_id,id,name,archived,raw_json) VALUES(?,?,?,?,?)",
                              (pid, xid, str(x.get("name") or x.get("nome") or ""), 1 if x.get("archived") else 0, canonical_json(x))); c["tags"] += 1

        # Complete 7.12.6 sync inventory. These rows are a normalized audit/query
        # index over every entity collection while raw profile payload remains the
        # compatibility authority during the prototype phase.
        for path in SYNCABLE_COLLECTION_PATHS:
            key = collection_path_key(path)
            items = path_get(d, path)
            if not isinstance(items, list):
                continue
            used_ids: set[str] = set()
            for i, x in enumerate(items):
                if not isinstance(x, dict):
                    continue
                xid = _safe_id(key.replace(".", "_"), x.get("id"), i)
                if xid in used_ids:
                    xid = f"{xid}__legacy_dup_{i}"
                used_ids.add(xid)
                event_date = str(next((x.get(k) for k in ("data", "date", "dueDate", "vencimento", "ym", "month", "competencia") if x.get(k) not in (None, "")), ""))
                related_id = next((x.get(k) for k in ("transactionId", "accountId", "fixaId", "assinaturaId", "boxId", "reservaId", "positionId", "cartaoId", "boletoId", "lembreteId") if x.get(k) not in (None, "")), None)
                status = str(next((x.get(k) for k in ("status", "situacao", "state", "tipo", "type", "mode") if x.get(k) not in (None, "")), ""))
                value = next((x.get(k) for k in ("valor", "amount", "value", "total", "saldo", "valorAtual", "saldoInicial", "brlAmount", "limite") if x.get(k) not in (None, "")), None)
                value_cents = money_to_cents(value) if value is not None else None
                raw = canonical_json(x)
                self.conn.execute(
                    "INSERT INTO normalized_entities(profile_id,collection_path,id,event_date,related_id,status,value_cents,raw_json,raw_sha256) VALUES(?,?,?,?,?,?,?,?,?)",
                    (pid, key, xid, event_date, None if related_id is None else str(related_id), status, value_cents, raw, sha256_bytes(raw.encode("utf-8"))),
                )
                c["normalized_entities"] += 1
        report = self._refresh_reference_issues(pid, d)
        c["reference_issues"] = len(report["issues"])
        self._record_derived_index_fingerprint(pid)
        return c

    def _refresh_reference_issues(self, profile_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        pid = str(profile_id)
        report = build_reference_integrity_report(data)
        self.conn.execute("DELETE FROM reference_issues WHERE profile_id=?", (pid,))
        now = int(time.time() * 1000)
        for issue in report["issues"]:
            key_material = canonical_json({k: issue.get(k) for k in ("kind","sourceCollection","sourceId","field","refCollection","refId")})
            issue_key = sha256_bytes(key_material.encode("utf-8"))
            self.conn.execute(
                "INSERT INTO reference_issues(profile_id,issue_key,severity,kind,source_collection,source_id,field_name,ref_collection,ref_id,legacy_rule,detected_at,raw_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, issue_key, str(issue["severity"]), str(issue["kind"]), str(issue["sourceCollection"]), str(issue["sourceId"]), str(issue["field"]), str(issue["refCollection"]), str(issue["refId"]), 1 if issue.get("legacyRule") else 0, now, canonical_json(issue)),
            )
        return report

    def audit_references(self, profile_id: Optional[str] = None) -> Dict[str, Any]:
        if profile_id is not None:
            pid = str(profile_id)
            report = build_reference_integrity_report(self.load_profile_data(pid))
            return {"profileId": pid, **report}
        profiles = self.list_profiles()
        per_profile: Dict[str, Any] = {}
        totals = {"error": 0, "warning": 0}
        for profile in profiles:
            pid = str(profile["id"])
            report = build_reference_integrity_report(self.load_profile_data(pid))
            per_profile[pid] = report
            for key, value in report["counts"].items():
                totals[key] = totals.get(key, 0) + int(value)
        return {"valid": totals.get("error", 0) == 0, "counts": totals, "profiles": per_profile}

    def load_profile_data(self, profile_id: str) -> Dict[str, Any]:
        row = self.conn.execute("SELECT raw_json,sha256 FROM profile_payloads WHERE profile_id=?", (str(profile_id),)).fetchone()
        if row is None:
            raise ValidationError(f"Unknown profile: {profile_id}")
        raw = str(row["raw_json"])
        if sha256_bytes(raw.encode("utf-8")) != row["sha256"]:
            raise IntegrityError("Profile payload checksum mismatch")
        data = strict_json_loads(raw, label=f"Profile payload {profile_id}", error_cls=IntegrityError)
        if not isinstance(data, dict):
            raise IntegrityError(f"Profile payload is not an object: {profile_id}")
        try:
            recanonical = canonical_json(data)
        except ValidationError as exc:
            raise IntegrityError(f"Profile payload is not canonical JSON: {profile_id}") from exc
        if recanonical != raw:
            raise IntegrityError(f"Profile payload is not canonical JSON: {profile_id}")
        return data


    def list_profiles(self) -> list[Dict[str, Any]]:
        profiles: list[Dict[str, Any]] = []
        for row in self.conn.execute("SELECT id,raw_json FROM profiles ORDER BY rowid"):
            pid, raw = str(row[0]), str(row[1])
            obj = strict_json_loads(raw, label=f"Profile metadata JSON for {pid}", error_cls=IntegrityError)
            if not isinstance(obj, dict) or str(obj.get("id") or "") != pid:
                raise IntegrityError(f"Profile metadata id mismatch: {pid}")
            if canonical_json(obj) != raw:
                raise IntegrityError(f"Profile metadata JSON is not canonical: {pid}")
            profiles.append(obj)
        return profiles

    def export_legacy_snapshot(self) -> Dict[str, Any]:
        profiles = self.list_profiles()
        data = {str(p["id"]): self.load_profile_data(str(p["id"])) for p in profiles}
        wrapper = copy.deepcopy(self._meta_get("legacy_wrapper", {}))
        config = copy.deepcopy(self._meta_get("config", {}))
        sync_meta = copy.deepcopy(self._meta_get("sync_meta", {}))
        wrapper.update({
            "type": BORION_ACCOUNT_BACKUP_TYPE,
            "profiles": profiles,
            "profileCount": len(profiles),
            "dataByProfile": data,
            "config": config,
            "__syncMeta640": sync_meta,
        })
        compact = {"profiles": profiles, "dataByProfile": data, "config": config, "__syncMeta640": sync_meta}
        integrity = copy.deepcopy(wrapper.get("integrity") or {})
        integrity.update({
            "sha256": sha256_bytes(canonical_json(compact).encode("utf-8")),
            "profileIds": [p.get("id") for p in profiles],
            "dataProfileIds": list(data.keys()),
        })
        wrapper["integrity"] = integrity
        # Snapshots finalized by 7.12.6 have a second checksum over the full
        # wrapper. Recompute it after Desktop-side edits instead of exporting a
        # stale checksum inherited from the source backup.
        if wrapper.get("snapshotChecksum") is not None or integrity.get("snapshotSha256") is not None or wrapper.get("snapshotId") is not None:
            canonical = copy.deepcopy(wrapper)
            canonical.pop("snapshotChecksum", None)
            ci = copy.deepcopy(canonical.get("integrity") or {})
            ci.pop("snapshotSha256", None)
            canonical["integrity"] = ci
            snapshot_hash = sha256_bytes(canonical_json(canonical).encode("utf-8"))
            wrapper["snapshotChecksum"] = snapshot_hash
            wrapper["integrity"]["snapshotSha256"] = snapshot_hash
        return wrapper

    def audit_inventory(self) -> Dict[str, Any]:
        profiles = self.list_profiles()
        per_profile = {}
        totals = {collection_path_key(path): 0 for path in SYNCABLE_COLLECTION_PATHS}
        for profile in profiles:
            pid = str(profile["id"])
            inv = collection_inventory(self.load_profile_data(pid))
            per_profile[pid] = inv
            for key, details in inv.items():
                totals[key] += int(details["count"])
        return {"profiles": per_profile, "totals": totals, "syncableCollectionCount": len(SYNCABLE_COLLECTION_PATHS)}

    def load_account_snapshot(self) -> Dict[str, Any]:
        profiles = self.list_profiles()
        revisions = {str(p["id"]): self.get_profile_revision(str(p["id"])) for p in profiles}
        profile_ids = [str(p["id"]) for p in profiles]
        cache = getattr(self, "_startup_payload_cache", None)
        cache_valid = (
            isinstance(cache, dict)
            and set(cache) == set(profile_ids)
            and int(self.conn.total_changes) == int(getattr(self, "_startup_cache_total_changes", -1))
            and int(self.conn.execute("PRAGMA data_version").fetchone()[0]) == int(getattr(self, "_startup_cache_data_version", -1))
        )
        if cache_valid:
            data_by_profile = {pid: cache[pid] for pid in profile_ids}
        else:
            data_by_profile = {pid: self.load_profile_data(pid) for pid in profile_ids}
        # One-shot only: subsequent callers re-validate canonical payloads normally.
        self._startup_payload_cache = None
        return {
            "profiles": profiles,
            "dataByProfile": data_by_profile,
            "config": copy.deepcopy(self._meta_get("config", {})),
            "__syncMeta640": copy.deepcopy(self._meta_get("sync_meta", {"schemaVersion": 6401})),
            "__desktopMeta": {"schemaVersion": SCHEMA_VERSION, "profileRevisions": revisions},
        }

    def save_profile_data(self, profile_id: str, data: Dict[str, Any], failure_injector: Optional[Callable[[str], None]] = None, *, expected_revision: Optional[int] = None) -> Dict[str, Any]:
        pid = str(profile_id)
        if not isinstance(data, dict):
            raise ValidationError("Profile data must be an object")
        if self.conn.execute("SELECT 1 FROM profiles WHERE id=?", (pid,)).fetchone() is None:
            raise ValidationError(f"Unknown profile: {pid}")
        before = self.load_profile_data(pid)
        before_revision = self.get_profile_revision(pid)
        candidate = copy.deepcopy(data)
        # Whole-profile saves are the atomic fallback for real Borion flows that
        # touch several collections at once (card parcel + expense mirror, reserve
        # + goal + agenda, invoice payment + liquidity/reserve movement). Preserve
        # pre-existing legacy issues, but never allow the compound save to create
        # a NEW broken relation.
        introduced_refs, tombstone_covered_refs = uncovered_new_reference_issues(before, candidate)
        if introduced_refs:
            first = introduced_refs[0]
            raise IntegrityError(
                f"Compound profile save would create broken reference: {first['kind']} "
                f"({first['sourceCollection']}:{first['sourceId']} -> {first['refCollection']}:{first['refId']})"
            )
        drop_reasons = detect_suspicious_profile_drop(before, candidate)
        if drop_reasons and not suspicious_drop_covered_by_new_tombstones(before, candidate, drop_reasons):
            details = ", ".join(f"{r['key']}:{r['before']}->{r['after']}" for r in drop_reasons)
            raise IntegrityError(f"Suspicious profile data drop blocked without new tombstone coverage: {details}")
        def failpoint(name: str) -> None:
            if failure_injector is not None:
                failure_injector(name)
        with self.conn:
            new_revision = self._replace_profile_payload(pid, candidate, expected_revision=expected_revision)
            failpoint("after_payload")
            counts = self._reindex_profile(pid, candidate)
            failpoint("after_reindex")
            # Prove that all object entities from the 29 sync collections reached
            # the generic normalized index before the transaction can commit.
            expected = 0
            for path in SYNCABLE_COLLECTION_PATHS:
                items = path_get(candidate, path)
                if isinstance(items, list):
                    expected += sum(1 for x in items if isinstance(x, dict))
            if counts.get("normalized_entities", 0) != expected:
                raise IntegrityError("Normalized entity count mismatch during profile save")
            failpoint("before_commit")
        try:
            if self.integrity_check() != "ok":
                raise IntegrityError("SQLite integrity_check failed after profile save")
            return {"profileId": pid, "revision": new_revision, "normalizedEntities": counts.get("normalized_entities", 0), "inventory": collection_inventory(candidate), "referenceIntegrity": build_reference_integrity_report(candidate), "dataGuard": {"suspiciousDropReasons": drop_reasons, "tombstoneCovered": bool(drop_reasons)}, "compoundGuard": {"newReferenceIssues": 0, "tombstoneCoveredReferenceIssues": len(tombstone_covered_refs)}}
        except Exception as post_error:
            # integrity_check runs after COMMIT. Roll back only if the durable row
            # is still exactly the revision/hash written by THIS save. A second
            # process may have committed a newer revision while post-commit checks
            # were running; overwriting that newer state would be data loss.
            candidate_raw = canonical_json(candidate)
            candidate_sha = sha256_bytes(candidate_raw.encode("utf-8"))
            # Acquire the writer lock BEFORE checking whether rollback is still
            # safe. The check and restore must be one atomic critical section;
            # otherwise another writer could slip between the CAS check and the
            # rollback transaction itself.
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                current = self.conn.execute(
                    "SELECT revision,sha256,raw_json FROM profile_payloads WHERE profile_id=?", (pid,)
                ).fetchone()
                rollback_safe = (
                    current is not None and int(current[0]) == int(new_revision)
                    and str(current[1]) == candidate_sha and str(current[2]) == candidate_raw
                )
                if not rollback_safe:
                    self.conn.rollback()
                    raise IntegrityError(
                        "Post-commit validation failed, but rollback was refused because the profile changed concurrently"
                    ) from post_error
                self._replace_profile_payload(pid, before, preserve_revision=before_revision)
                self._reindex_profile(pid, before)
                self.conn.commit()
            except Exception:
                if self.conn.in_transaction:
                    self.conn.rollback()
                raise
            raise post_error

    def save_profiles(self, profiles: list[Dict[str, Any]]) -> Dict[str, Any]:
        if not isinstance(profiles, list):
            raise ValidationError("profiles must be an array")
        seen: set[str] = set()
        normalized: list[Dict[str, Any]] = []
        for profile in profiles:
            if not isinstance(profile, dict) or profile.get("id") is None:
                raise ValidationError("Profile without id")
            pid = str(profile["id"])
            if pid in seen:
                raise ValidationError("Duplicate profile id")
            seen.add(pid)
            normalized.append(copy.deepcopy(profile))
        existing_ids = {str(r[0]) for r in self.conn.execute("SELECT id FROM profiles")}
        unknown = sorted(str(p["id"]) for p in normalized if str(p["id"]) not in existing_ids)
        if unknown:
            raise ValidationError(f"Unknown profile(s) in save_profiles; create explicitly first: {', '.join(unknown)}")
        with self.conn:
            for profile in normalized:
                pid = str(profile["id"])
                cur = self.conn.execute(
                    "UPDATE profiles SET name=?,email=?,cloud=?,created_at=?,updated_at=?,raw_json=? WHERE id=?",
                    (str(profile.get("name") or ""), str(profile.get("email") or ""), 1 if profile.get("cloud") else 0, profile.get("createdAt"), profile.get("updatedAt"), canonical_json(profile), pid),
                )
                if cur.rowcount != 1:
                    raise IntegrityError(f"Profile metadata update lost target row: {pid}")
            # Deliberately do not delete profiles omitted by this payload. Deletion
            # is an explicit operation so a transient UI list cannot erase finance data.
            config = copy.deepcopy(self._meta_get("config", {}))
            config["profileOrder"] = [str(p["id"]) for p in normalized]
            self._meta_set("config", config)
        return {"saved": len(normalized), "preservedDatabaseProfiles": self.conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]}

    def save_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """Persist UI preferences without allowing stale UI state to reorder profiles.

        Profile order is owned by save_profiles(), because profile metadata/order must
        move together. A delayed theme/font save therefore cannot roll profileOrder
        back to an older array captured by the WebView.
        """
        if not isinstance(config, dict):
            raise ValidationError("config must be an object")
        candidate = copy.deepcopy(config)
        current = copy.deepcopy(self._meta_get("config", {}))
        if not isinstance(current, dict):
            raise IntegrityError("Stored config is not an object")
        authoritative_order = current.get("profileOrder")
        if not isinstance(authoritative_order, list):
            authoritative_order = [str(p["id"]) for p in self.list_profiles()]
        candidate["profileOrder"] = [str(x) for x in authoritative_order]
        with self.conn:
            self._meta_set("config", candidate)
        return {"ok": True, "config": copy.deepcopy(candidate)}

    @staticmethod
    def _validate_collection_path(path: Iterable[str]) -> tuple[str, ...]:
        resolved = tuple(str(x) for x in path)
        if resolved not in SYNCABLE_COLLECTION_PATHS:
            raise ValidationError(f"Unsupported collection: {collection_path_key(resolved)}")
        return resolved

    def create_entity(self, profile_id: str, path: Iterable[str], item: Dict[str, Any], *, id_prefix: str = "entity", failure_injector: Optional[Callable[[str], None]] = None, expected_revision: Optional[int] = None) -> Dict[str, Any]:
        pid = str(profile_id)
        resolved = self._validate_collection_path(path)
        if not isinstance(item, dict):
            raise ValidationError("Entity must be an object")
        candidate = copy.deepcopy(item)
        candidate["id"] = str(candidate.get("id") or f"{id_prefix}_{uuid.uuid4().hex}")
        data = self.load_profile_data(pid)
        before = copy.deepcopy(data)
        arr = path_get_or_create_list(data, resolved)
        if any(isinstance(x, dict) and str(x.get("id")) == candidate["id"] for x in arr):
            raise ValidationError("Entity id already exists")
        arr.append(candidate)
        introduced = newly_introduced_reference_issues(before, data)
        if introduced:
            first = introduced[0]
            raise ValidationError(f"Operation would create broken reference: {first['kind']} ({first['refId']})")
        def failpoint(name: str) -> None:
            if failure_injector is not None:
                failure_injector(name)
        with self.conn:
            self._replace_profile_payload(pid, data, expected_revision=expected_revision)
            failpoint("after_payload")
            self._reindex_profile(pid, data)
            failpoint("after_reindex")
        return copy.deepcopy(candidate)

    def update_entity(self, profile_id: str, path: Iterable[str], entity_id: str, patch: Dict[str, Any], *, failure_injector: Optional[Callable[[str], None]] = None, expected_revision: Optional[int] = None) -> Dict[str, Any]:
        pid, eid = str(profile_id), str(entity_id)
        resolved = self._validate_collection_path(path)
        if not isinstance(patch, dict):
            raise ValidationError("Patch must be an object")
        data = self.load_profile_data(pid)
        before = copy.deepcopy(data)
        arr = path_get_or_create_list(data, resolved)
        matching = [entry for entry in arr if isinstance(entry, dict) and str(entry.get("id")) == eid]
        if not matching:
            raise ValidationError("Entity not found")
        if len(matching) > 1:
            raise ValidationError(f"Ambiguous legacy entity id in {collection_path_key(resolved)}: {eid}")
        found = matching[0]
        found.update(copy.deepcopy(patch))
        found["id"] = eid
        introduced = newly_introduced_reference_issues(before, data)
        if introduced:
            first = introduced[0]
            raise ValidationError(f"Operation would create broken reference: {first['kind']} ({first['refId']})")
        def failpoint(name: str) -> None:
            if failure_injector is not None:
                failure_injector(name)
        with self.conn:
            self._replace_profile_payload(pid, data, expected_revision=expected_revision)
            failpoint("after_payload")
            self._reindex_profile(pid, data)
            failpoint("after_reindex")
        return copy.deepcopy(found)

    def delete_entity(self, profile_id: str, path: Iterable[str], entity_id: str, *, failure_injector: Optional[Callable[[str], None]] = None, expected_revision: Optional[int] = None) -> bool:
        pid, eid = str(profile_id), str(entity_id)
        resolved = self._validate_collection_path(path)
        key = collection_path_key(resolved)
        # CAS is a mutation precondition, not merely a write-time optimization.
        # Check it before returning a no-op for a missing entity so a stale UI
        # cannot receive an apparently successful response at a newer revision.
        current_revision = self.get_profile_revision(pid)
        if expected_revision is not None and int(expected_revision) != current_revision:
            raise ConflictError(f"Profile revision conflict: expected {expected_revision}, current {current_revision}")
        data = self.load_profile_data(pid)
        arr = path_get_or_create_list(data, resolved)
        matches = [entry for entry in arr if isinstance(entry, dict) and str(entry.get("id")) == eid]
        if not matches:
            return False
        if len(matches) > 1:
            raise ValidationError(f"Ambiguous legacy entity id in {key}: {eid}")
        removed = copy.deepcopy(matches[0])
        kept = [entry for entry in arr if entry is not matches[0]]
        # Mutate the nested list in place so the original profile shape remains intact.
        before = copy.deepcopy(data)
        # Reconstruct `before` because `data` currently still contains the entity.
        arr[:] = kept
        introduced = newly_introduced_reference_issues(before, data)
        if introduced:
            first = introduced[0]
            raise ValidationError(f"Entity is still referenced: {first['kind']} ({first['sourceCollection']}:{first['sourceId']})")
        raw = canonical_json(removed)
        def failpoint(name: str) -> None:
            if failure_injector is not None:
                failure_injector(name)
        with self.conn:
            self.conn.execute(
                "INSERT INTO entity_tombstones(tombstone_id,profile_id,collection_path,entity_id,deleted_at,raw_json,raw_sha256) VALUES(?,?,?,?,?,?,?)",
                (f"et_{uuid.uuid4().hex}", pid, key, eid, int(time.time() * 1000), raw, sha256_bytes(raw.encode("utf-8"))),
            )
            failpoint("after_tombstone")
            self._replace_profile_payload(pid, data, expected_revision=expected_revision)
            self._reindex_profile(pid, data)
            failpoint("after_reindex")
        return True

    def apply_compound_operations(
        self,
        profile_id: str,
        operations: list[Dict[str, Any]],
        *,
        kind: str = "compound",
        expected_revision: Optional[int] = None,
        failure_injector: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """Apply a bounded multi-collection business mutation atomically.

        This is the native replacement for legacy UI flows that intentionally touch
        several collections in one action (invoice payment + reserve move, card
        parcel + expense mirror, subscription occurrence + transaction, etc.).
        The API is collection-whitelisted and exposes no SQL/filesystem primitive.
        """
        pid = str(profile_id)
        if not isinstance(operations, list) or not operations:
            raise ValidationError("Compound operation requires a non-empty operations array")
        if len(operations) > 256:
            raise ValidationError("Compound operation is too large")
        op_kind = str(kind or "compound").strip()[:80] or "compound"
        before = self.load_profile_data(pid)
        before_revision = self.get_profile_revision(pid)
        if expected_revision is not None and int(expected_revision) != before_revision:
            raise ConflictError(f"Profile revision conflict: expected {expected_revision}, current {before_revision}")
        candidate = copy.deepcopy(before)
        results: list[Dict[str, Any]] = []
        deleted_rows: list[tuple[str, str, str]] = []

        for index, operation in enumerate(operations):
            if not isinstance(operation, dict):
                raise ValidationError(f"Compound operation #{index} must be an object")
            action = str(operation.get("action") or "").lower().strip()
            raw_path = operation.get("path")
            if isinstance(raw_path, str):
                resolved = tuple(x for x in raw_path.split(".") if x)
            elif isinstance(raw_path, (list, tuple)):
                resolved = tuple(str(x) for x in raw_path)
            else:
                raise ValidationError(f"Compound operation #{index} requires path")
            resolved = self._validate_collection_path(resolved)
            key = collection_path_key(resolved)
            arr = path_get_or_create_list(candidate, resolved)

            if action == "create":
                item = operation.get("item")
                if not isinstance(item, dict):
                    raise ValidationError(f"Compound create #{index} requires item")
                entity = copy.deepcopy(item)
                entity["id"] = str(entity.get("id") or f"compound_{uuid.uuid4().hex}")
                if any(isinstance(x, dict) and str(x.get("id")) == entity["id"] for x in arr):
                    raise ValidationError(f"Entity id already exists in {key}: {entity['id']}")
                arr.append(entity)
                results.append({"action": "create", "path": key, "entityId": entity["id"], "entity": copy.deepcopy(entity)})
                continue

            entity_id = str(operation.get("entityId") or "").strip()
            if not entity_id:
                raise ValidationError(f"Compound {action or 'operation'} #{index} requires entityId")
            found_indices = [i for i, x in enumerate(arr) if isinstance(x, dict) and str(x.get("id")) == entity_id]
            if not found_indices:
                raise ValidationError(f"Entity not found in {key}: {entity_id}")
            if len(found_indices) > 1:
                raise ValidationError(f"Ambiguous legacy entity id in {key}: {entity_id}")
            found_index = found_indices[0]

            if action == "update":
                patch = operation.get("patch")
                if not isinstance(patch, dict):
                    raise ValidationError(f"Compound update #{index} requires patch")
                updated = copy.deepcopy(arr[found_index])
                updated.update(copy.deepcopy(patch))
                updated["id"] = entity_id
                arr[found_index] = updated
                results.append({"action": "update", "path": key, "entityId": entity_id, "entity": copy.deepcopy(updated)})
                continue

            if action == "delete":
                removed = copy.deepcopy(arr[found_index])
                del arr[found_index]
                raw = canonical_json(removed)
                deleted_rows.append((key, entity_id, raw))
                results.append({"action": "delete", "path": key, "entityId": entity_id})
                continue

            raise ValidationError(f"Unsupported compound action: {action}")

        introduced = newly_introduced_reference_issues(before, candidate)
        if introduced:
            first = introduced[0]
            raise ValidationError(
                f"Compound operation would create broken reference: {first['kind']} "
                f"({first['sourceCollection']}:{first['sourceId']} -> {first['refCollection']}:{first['refId']})"
            )
        drop_reasons = detect_suspicious_profile_drop(before, candidate)
        if drop_reasons:
            explicitly_deleted: Dict[str, set[str]] = {}
            for key, entity_id, _raw in deleted_rows:
                explicitly_deleted.setdefault(key, set()).add(entity_id)
            path_by_key = {collection_path_key(path): path for path in CRITICAL_DATA_GUARD_PATHS}
            covered = True
            for reason in drop_reasons:
                key = str(reason.get("key") or "")
                path = path_by_key.get(key)
                if path is None:
                    covered = False
                    break
                removed = _record_ids_at(before, path) - _record_ids_at(candidate, path)
                required = max(0, int(reason.get("before") or 0) - int(reason.get("after") or 0))
                if len(removed & explicitly_deleted.get(key, set())) < required:
                    covered = False
                    break
            if not covered:
                details = ", ".join(f"{x['key']} {x['before']}→{x['after']}" for x in drop_reasons)
                raise IntegrityError(f"Suspicious compound data drop blocked: {details}")

        before_raw = canonical_json(before)
        after_raw = canonical_json(candidate)
        before_sha = sha256_bytes(before_raw.encode("utf-8"))
        after_sha = sha256_bytes(after_raw.encode("utf-8"))
        operation_id = f"op_{uuid.uuid4().hex}"

        def failpoint(name: str) -> None:
            if failure_injector is not None:
                failure_injector(name)

        with self.conn:
            now = int(time.time() * 1000)
            for key, entity_id, raw in deleted_rows:
                self.conn.execute(
                    "INSERT INTO entity_tombstones(tombstone_id,profile_id,collection_path,entity_id,deleted_at,raw_json,raw_sha256) VALUES(?,?,?,?,?,?,?)",
                    (f"et_{uuid.uuid4().hex}", pid, key, entity_id, now, raw, sha256_bytes(raw.encode("utf-8"))),
                )
            failpoint("after_tombstones")
            new_revision = self._replace_profile_payload(pid, candidate, expected_revision=before_revision)
            failpoint("after_payload")
            counts = self._reindex_profile(pid, candidate)
            failpoint("after_reindex")
            audit_record = {
                "operationId": operation_id,
                "profileId": pid,
                "kind": op_kind,
                "operationCount": len(operations),
                "beforeSha256": before_sha,
                "afterSha256": after_sha,
                "revisionBefore": before_revision,
                "revisionAfter": new_revision,
                "operations": [{k: v for k, v in item.items() if k in ("action", "path", "entityId")} for item in results],
            }
            self.conn.execute(
                "INSERT INTO compound_operations(operation_id,profile_id,kind,operation_count,before_sha256,after_sha256,created_at,raw_json) VALUES(?,?,?,?,?,?,?,?)",
                (operation_id, pid, op_kind, len(operations), before_sha, after_sha, now, canonical_json(audit_record)),
            )
            failpoint("before_commit")

        return {
            "ok": True,
            "operationId": operation_id,
            "kind": op_kind,
            "profileId": pid,
            "revision": new_revision,
            "operationCount": len(operations),
            "results": results,
            "beforeSha256": before_sha,
            "afterSha256": after_sha,
            "normalizedEntities": counts.get("normalized_entities", 0),
            "referenceIntegrity": build_reference_integrity_report(candidate),
        }

    def list_compound_operations(self, profile_id: str, limit: int = 50) -> list[Dict[str, Any]]:
        bounded = max(1, min(int(limit), 500))
        rows = self.conn.execute(
            "SELECT raw_json FROM compound_operations WHERE profile_id=? ORDER BY created_at DESC, operation_id DESC LIMIT ?",
            (str(profile_id), bounded),
        )
        result = []
        for row in rows:
            raw = str(row[0])
            obj = strict_json_loads(raw, label="Compound operation audit row", error_cls=IntegrityError)
            if canonical_json(obj) != raw:
                raise IntegrityError("Compound operation audit row is not canonical JSON")
            result.append(obj)
        return result

    def create_profile(self, profile: Dict[str, Any], data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not isinstance(profile, dict):
            raise ValidationError("Profile must be an object")
        candidate = copy.deepcopy(profile)
        candidate["id"] = str(candidate.get("id") or f"profile_{uuid.uuid4().hex}")
        pid = candidate["id"]
        if self.conn.execute("SELECT 1 FROM profiles WHERE id=?", (pid,)).fetchone() is not None:
            raise ValidationError("Profile id already exists")
        payload = copy.deepcopy(data) if data is not None else empty_profile_data()
        if not isinstance(payload, dict):
            raise ValidationError("Profile data must be an object")
        with self.conn:
            self.conn.execute(
                "INSERT INTO profiles(id,name,email,cloud,created_at,updated_at,raw_json) VALUES(?,?,?,?,?,?,?)",
                (pid, str(candidate.get("name") or ""), str(candidate.get("email") or ""), 1 if candidate.get("cloud") else 0, candidate.get("createdAt"), candidate.get("updatedAt"), canonical_json(candidate)),
            )
            self._replace_profile_payload(pid, payload)
            self._reindex_profile(pid, payload)
            config = copy.deepcopy(self._meta_get("config", {}))
            order = [str(x) for x in config.get("profileOrder", []) if str(x) != pid]
            order.append(pid)
            config["profileOrder"] = order
            self._meta_set("config", config)
        return copy.deepcopy(candidate)

    def delete_profile(self, profile_id: str, backup_dir: os.PathLike | str, *, reason: str = "", expected_revision: Optional[int] = None, failure_injector: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
        pid = str(profile_id)
        row = self.conn.execute("SELECT raw_json FROM profiles WHERE id=?", (pid,)).fetchone()
        if row is None:
            raise ValidationError("Profile not found")
        current_revision = self.get_profile_revision(pid)
        if expected_revision is not None and int(expected_revision) != current_revision:
            raise ConflictError(f"Profile revision conflict: expected {expected_revision}, current {current_revision}")
        payload = self.load_profile_data(pid)
        profile_raw = str(row[0])
        payload_raw = canonical_json(payload)
        backup_dir = Path(backup_dir)
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = backup_dir / f"pre-delete-profile-{pid}-{int(time.time()*1000)}.borion"
        # Backup is outside the delete transaction intentionally: deletion does not
        # begin unless a complete, validated .borion file exists on disk.
        self.create_borion_backup(backup_path, backup_type="pre-profile-delete")
        validate_borion_archive(backup_path)
        def failpoint(name: str) -> None:
            if failure_injector is not None:
                failure_injector(name)
        try:
            with self.conn:
                self.conn.execute(
                    "INSERT INTO profile_tombstones(tombstone_id,profile_id,deleted_at,profile_raw_json,payload_raw_json,payload_sha256,backup_path,reason) VALUES(?,?,?,?,?,?,?,?)",
                    (f"pt_{uuid.uuid4().hex}", pid, int(time.time() * 1000), profile_raw, payload_raw, sha256_bytes(payload_raw.encode("utf-8")), str(backup_path), str(reason or "")),
                )
                failpoint("after_tombstone")
                self.conn.execute("DELETE FROM profiles WHERE id=?", (pid,))
                config = copy.deepcopy(self._meta_get("config", {}))
                config["profileOrder"] = [str(x) for x in config.get("profileOrder", []) if str(x) != pid]
                self._meta_set("config", config)
                failpoint("before_commit")
        except Exception:
            # The backup is useful only if the delete transaction commits a tombstone.
            # Remove the just-created orphan on normal transactional failure; a
            # deletion failure itself must never prevent the profile rollback.
            try:
                backup_path.unlink(missing_ok=True)
            except Exception:
                pass
            raise
        return {"profileId": pid, "backup": str(backup_path), "deleted": True}

    def _deleted_profile_backup_binding_ok(self, row: sqlite3.Row | tuple) -> bool:
        """Deep-verify one tombstone backup without mutating the live database."""
        try:
            pid, tombstone_profile_raw, backup_path, tombstone_sha = str(row[1]), str(row[3]), Path(str(row[4])), str(row[6])
            if not backup_path.is_file(): return False
            manifest = validate_borion_archive(backup_path)
            with tempfile.TemporaryDirectory(prefix="borion_deleted_verify_") as td:
                snapshot = Path(td) / "snapshot.sqlite"
                with zipfile.ZipFile(backup_path, "r") as z:
                    streamed = stream_zip_member_to_file(z, "database/borion.sqlite", snapshot)
                expected_db = manifest.get("database") or {}
                if str(streamed["sha256"]) != str(expected_db.get("sha256") or "") or int(streamed["size"]) != int(expected_db.get("size") or -1): return False
                src = sqlite3.connect(f"file:{snapshot.as_posix()}?mode=ro", uri=True)
                try:
                    profile_row = src.execute("SELECT raw_json FROM profiles WHERE id=?", (pid,)).fetchone()
                    payload_row = src.execute("SELECT raw_json,sha256 FROM profile_payloads WHERE profile_id=?", (pid,)).fetchone()
                finally: src.close()
            if profile_row is None or payload_row is None: return False
            profile_raw, payload_raw, payload_sha = str(profile_row[0]), str(payload_row[0]), str(payload_row[1])
            if profile_raw != tombstone_profile_raw or payload_sha != tombstone_sha or sha256_bytes(payload_raw.encode("utf-8")) != tombstone_sha: return False
            profile_obj = strict_json_loads(profile_raw, label="Deleted profile verification metadata", error_cls=IntegrityError)
            payload_obj = strict_json_loads(payload_raw, label="Deleted profile verification payload", error_cls=IntegrityError)
            return isinstance(profile_obj, dict) and str(profile_obj.get("id") or "") == pid and isinstance(payload_obj, dict) and canonical_json(profile_obj) == profile_raw and canonical_json(payload_obj) == payload_raw
        except Exception:
            return False

    def list_deleted_profiles(self, limit: int = 100, *, verify_profile_id: Optional[str] = None) -> list[Dict[str, Any]]:
        """List recoverable profile tombstones without exposing finance payloads."""
        bounded = max(1, min(int(limit), 500))
        result: list[Dict[str, Any]] = []
        rows = self.conn.execute(
            "SELECT pt.tombstone_id,pt.profile_id,pt.deleted_at,pt.profile_raw_json,pt.backup_path,pt.reason,pt.payload_sha256 "
            "FROM profile_tombstones pt "
            "WHERE NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=pt.profile_id) "
            "ORDER BY pt.deleted_at DESC,pt.tombstone_id DESC LIMIT ?",
            (bounded,),
        )
        for row in rows:
            try:
                profile = json.loads(str(row[3]))
            except Exception:
                profile = {}
            backup = Path(str(row[4]))
            deep_verify = verify_profile_id is not None and str(row[1]) == str(verify_profile_id)
            backup_verified = self._deleted_profile_backup_binding_ok(row) if deep_verify else False
            result.append({
                "tombstoneId": str(row[0]),
                "profileId": str(row[1]),
                "deletedAt": int(row[2]),
                "name": str(profile.get("name") or ""),
                "reason": str(row[5] or ""),
                "backupAvailable": backup.is_file(),
                "backupVerified": bool(backup_verified),
                "payloadSha256": str(row[6]),
            })
        return result

    def restore_deleted_profile(self, tombstone_id: str) -> Dict[str, Any]:
        """Explicitly recover one deleted profile from its verified pre-delete backup.

        Restore consumes the tombstone atomically. A retry after a lost IPC response
        is idempotent from a tombstone-specific durable receipt. lastProfileRestore is
        retained only as human/audit-facing latest-restore metadata.
        """
        tid = str(tombstone_id or "").strip()
        if not tid:
            raise ValidationError("Profile tombstone id is required")
        row = self.conn.execute(
            "SELECT profile_id,payload_sha256,backup_path,profile_raw_json FROM profile_tombstones WHERE tombstone_id=?",
            (tid,),
        ).fetchone()
        if row is None:
            marker = self._meta_get(f"profileRestoreReceipt:{tid}", None)
            if not isinstance(marker, dict):
                # Backward compatibility for pre-V46 databases that only recorded
                # one lastProfileRestore marker.
                marker = self._meta_get("lastProfileRestore", {})
            if isinstance(marker, dict) and str(marker.get("tombstoneId") or "") == tid:
                pid = str(marker.get("profileId") or "")
                expected_sha = str(marker.get("payloadSha256") or "")
                expected_revision = int(marker.get("revision") or 0)
                current = self.conn.execute(
                    "SELECT raw_json,sha256,revision FROM profile_payloads WHERE profile_id=?", (pid,)
                ).fetchone()
                live = self.conn.execute("SELECT 1 FROM profiles WHERE id=?", (pid,)).fetchone()
                if current is not None and live is not None:
                    raw, stored_sha, revision = str(current[0]), str(current[1]), int(current[2] or 0)
                    if revision == expected_revision and stored_sha == expected_sha and sha256_bytes(raw.encode("utf-8")) == expected_sha:
                        return {"ok": True, "profileId": pid, "revision": revision, "tombstoneId": tid,
                                "backup": str(marker.get("backup") or ""), "tombstoneConsumed": True}
            raise ValidationError("Profile tombstone not found")
        pid, tombstone_sha, backup_path, tombstone_profile_raw = str(row[0]), str(row[1]), Path(str(row[2])), str(row[3])
        if self.conn.execute("SELECT 1 FROM profiles WHERE id=?", (pid,)).fetchone() is not None:
            raise ValidationError("Profile already exists; refusing duplicate restore")
        if not backup_path.is_file():
            raise ValidationError("Pre-delete backup is missing; deleted profile restore is blocked")
        backup_manifest = validate_borion_archive(backup_path)
        with tempfile.TemporaryDirectory(prefix="borion_profile_restore_") as td:
            snapshot = Path(td) / "snapshot.sqlite"
            with zipfile.ZipFile(backup_path, "r") as z:
                streamed = stream_zip_member_to_file(z, "database/borion.sqlite", snapshot)
            expected_db = backup_manifest.get("database") or {}
            if str(streamed["sha256"]) != str(expected_db.get("sha256") or "") or int(streamed["size"]) != int(expected_db.get("size") or -1):
                raise IntegrityError("Pre-delete backup changed between validation and profile restore")
            src = sqlite3.connect(f"file:{snapshot.as_posix()}?mode=ro", uri=True)
            try:
                profile_row = src.execute("SELECT raw_json FROM profiles WHERE id=?", (pid,)).fetchone()
                payload_row = src.execute(
                    "SELECT raw_json,sha256,revision FROM profile_payloads WHERE profile_id=?", (pid,)
                ).fetchone()
            finally:
                src.close()
        if profile_row is None or payload_row is None:
            raise IntegrityError("Pre-delete backup does not contain the deleted profile")
        profile_raw = str(profile_row[0]); payload_raw = str(payload_row[0])
        payload_sha = str(payload_row[1]); revision = int(payload_row[2] or 0)
        actual_sha = sha256_bytes(payload_raw.encode("utf-8"))
        if actual_sha != payload_sha or payload_sha != tombstone_sha:
            raise IntegrityError("Deleted profile payload does not match tombstone/backup integrity metadata")
        profile_obj = strict_json_loads(profile_raw, label="Deleted profile metadata", error_cls=IntegrityError)
        payload_obj = strict_json_loads(payload_raw, label="Deleted profile payload", error_cls=IntegrityError)
        try:
            if canonical_json(profile_obj) != profile_raw:
                raise IntegrityError("Deleted profile backup metadata is not canonical JSON")
            if canonical_json(payload_obj) != payload_raw:
                raise IntegrityError("Deleted profile backup payload is not canonical JSON")
        except ValidationError as exc:
            raise IntegrityError("Deleted profile backup JSON is not canonical") from exc
        if profile_raw != tombstone_profile_raw:
            raise IntegrityError("Deleted profile metadata does not match tombstone/backup integrity metadata")
        if not isinstance(profile_obj, dict) or str(profile_obj.get("id") or "") != pid or not isinstance(payload_obj, dict):
            raise IntegrityError("Deleted profile backup metadata is inconsistent")
        with self.conn:
            self.conn.execute(
                "INSERT INTO profiles(id,name,email,cloud,created_at,updated_at,raw_json) VALUES(?,?,?,?,?,?,?)",
                (pid, str(profile_obj.get("name") or ""), str(profile_obj.get("email") or ""), 1 if profile_obj.get("cloud") else 0,
                 profile_obj.get("createdAt"), profile_obj.get("updatedAt"), profile_raw),
            )
            self._replace_profile_payload(pid, payload_obj, preserve_revision=revision)
            self._reindex_profile(pid, payload_obj)
            config = copy.deepcopy(self._meta_get("config", {}))
            order = [str(x) for x in config.get("profileOrder", []) if str(x) != pid]
            order.append(pid)
            config["profileOrder"] = order
            self._meta_set("config", config)
            restore_receipt = {
                "tombstoneId": tid, "profileId": pid, "at": int(time.time() * 1000),
                "source": "verified-pre-delete-backup", "backup": str(backup_path),
                "payloadSha256": payload_sha, "revision": revision,
            }
            self._meta_set("lastProfileRestore", restore_receipt)
            self._meta_set(f"profileRestoreReceipt:{tid}", restore_receipt)
            consumed = self.conn.execute("DELETE FROM profile_tombstones WHERE tombstone_id=?", (tid,)).rowcount
            if consumed != 1:
                raise IntegrityError("Restored profile tombstone disappeared before consume")
            report = self.health_report()
            if not report["ok"]:
                raise IntegrityError("Database health check failed before profile restore commit")
        return {"ok": True, "profileId": pid, "revision": revision, "tombstoneId": tid, "backup": str(backup_path), "tombstoneConsumed": True}

    # Explicit UI-facing wrappers for critical Borion modules. All route through
    # the same lossless, transactional canonical-payload path.
    def create_account(self, profile_id: str, item: Dict[str, Any]) -> Dict[str, Any]: return self.create_entity(profile_id, ("contas",), item, id_prefix="account")
    def update_account(self, profile_id: str, entity_id: str, patch: Dict[str, Any]) -> Dict[str, Any]: return self.update_entity(profile_id, ("contas",), entity_id, patch)
    def delete_account(self, profile_id: str, entity_id: str) -> bool: return self.delete_entity(profile_id, ("contas",), entity_id)
    def create_card(self, profile_id: str, item: Dict[str, Any]) -> Dict[str, Any]: return self.create_entity(profile_id, ("cartoes",), item, id_prefix="card")
    def update_card(self, profile_id: str, entity_id: str, patch: Dict[str, Any]) -> Dict[str, Any]: return self.update_entity(profile_id, ("cartoes",), entity_id, patch)
    def delete_card(self, profile_id: str, entity_id: str) -> bool: return self.delete_entity(profile_id, ("cartoes",), entity_id)
    def create_fixed_expense(self, profile_id: str, item: Dict[str, Any]) -> Dict[str, Any]: return self.create_entity(profile_id, ("fixas",), item, id_prefix="fixed")
    def update_fixed_expense(self, profile_id: str, entity_id: str, patch: Dict[str, Any]) -> Dict[str, Any]: return self.update_entity(profile_id, ("fixas",), entity_id, patch)
    def delete_fixed_expense(self, profile_id: str, entity_id: str) -> bool: return self.delete_entity(profile_id, ("fixas",), entity_id)
    def create_boleto(self, profile_id: str, item: Dict[str, Any]) -> Dict[str, Any]: return self.create_entity(profile_id, ("boletos",), item, id_prefix="boleto")
    def create_transfer(self, profile_id: str, item: Dict[str, Any]) -> Dict[str, Any]: return self.create_entity(profile_id, ("transferencias",), item, id_prefix="transfer")
    def create_goal(self, profile_id: str, item: Dict[str, Any]) -> Dict[str, Any]: return self.create_entity(profile_id, ("metas",), item, id_prefix="goal")
    def create_subscription(self, profile_id: str, item: Dict[str, Any]) -> Dict[str, Any]: return self.create_entity(profile_id, ("assinaturas",), item, id_prefix="subscription")
    def create_check(self, profile_id: str, item: Dict[str, Any]) -> Dict[str, Any]: return self.create_entity(profile_id, ("cheques", "items"), item, id_prefix="check")
    def create_reserve_box(self, profile_id: str, item: Dict[str, Any]) -> Dict[str, Any]: return self.create_entity(profile_id, ("reservas", "boxes"), item, id_prefix="reserve_box")
    def create_reserve_move(self, profile_id: str, item: Dict[str, Any]) -> Dict[str, Any]: return self.create_entity(profile_id, ("reservas", "moves"), item, id_prefix="reserve_move")

    def create_transaction(self, profile_id: str, tx: Dict[str, Any]) -> Dict[str, Any]:
        return self.create_entity(profile_id, ("transacoes",), tx, id_prefix="tx")

    def update_transaction(self, profile_id: str, transaction_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        return self.update_entity(profile_id, ("transacoes",), transaction_id, patch)

    def delete_transaction(self, profile_id: str, transaction_id: str) -> bool:
        return self.delete_entity(profile_id, ("transacoes",), transaction_id)

    def query_transactions(self, profile_id: str, date_from: str = "", date_to: str = "9999-12-31") -> list[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT raw_json FROM transactions WHERE profile_id=? AND tx_date>=? AND tx_date<=? ORDER BY tx_date,id",
            (str(profile_id), date_from, date_to),
        )
        result = []
        for row in rows:
            raw = str(row[0])
            obj = strict_json_loads(raw, label="Derived transaction row", error_cls=IntegrityError)
            if canonical_json(obj) != raw:
                raise IntegrityError("Derived transaction row is not canonical JSON")
            result.append(obj)
        return result

    def create_sqlite_snapshot(self, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        self.conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
        out = sqlite3.connect(destination)
        try:
            self.conn.backup(out)
        finally:
            out.close()
        chk = sqlite3.connect(destination)
        try:
            row = chk.execute("PRAGMA integrity_check").fetchone()
            if not row or row[0] != "ok":
                raise IntegrityError("Snapshot integrity_check failed")
            if list(chk.execute("PRAGMA foreign_key_check")):
                raise IntegrityError("Snapshot foreign_key_check failed")
        finally:
            chk.close()

    def create_borion_backup(self, destination: os.PathLike | str, backup_type: str = "manual") -> Path:
        destination = Path(destination)
        assert_archive_destination_safe(destination, [self.path, Path(str(self.path) + "-wal"), Path(str(self.path) + "-shm")])
        # A backup must never preserve a known-drifted query index. Old untracked
        # checkpoints get one lossless derived-only rebuild from canonical payload.
        self.assert_derived_indexes_intact(repair_untracked=True)
        destination.parent.mkdir(parents=True, exist_ok=True)
        page_count = int(self.conn.execute("PRAGMA page_count").fetchone()[0] or 0)
        page_size = int(self.conn.execute("PRAGMA page_size").fetchone()[0] or 4096)
        logical_bytes = max(1, page_count * page_size)
        ensure_free_space(destination.parent, max(16 * 1024 * 1024, logical_bytes * 3), operation="Borion backup")
        with tempfile.TemporaryDirectory(prefix="borion_backup_") as td:
            root = Path(td)
            dbdir = root / "database"; dbdir.mkdir()
            dbfile = dbdir / "borion.sqlite"
            self.create_sqlite_snapshot(dbfile)
            db_hash = sha256_file(dbfile)
            manifest = {
                "format": "borion-desktop-backup",
                "formatVersion": BACKUP_FORMAT_VERSION,
                "schemaVersion": SCHEMA_VERSION,
                "integrityPolicyVersion": BACKUP_INTEGRITY_POLICY_VERSION,
                "createdAt": int(time.time() * 1000),
                "backupType": backup_type,
                "database": {"path": "database/borion.sqlite", "sha256": db_hash, "size": dbfile.stat().st_size},
                "profileCount": self.conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0],
                "recordCounts": {
                    "transactions": self.conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0],
                    "normalizedEntities": self.conn.execute("SELECT COUNT(*) FROM normalized_entities").fetchone()[0],
                    "byCollection": {r[0]: r[1] for r in self.conn.execute("SELECT collection_path,COUNT(*) FROM normalized_entities GROUP BY collection_path ORDER BY collection_path")},
                },
            }
            manifest_bytes = (canonical_json(manifest) + "\n").encode("utf-8")
            (root / "manifest.json").write_bytes(manifest_bytes)
            hashes = {"manifest.json": sha256_bytes(manifest_bytes), "database/borion.sqlite": db_hash}
            (root / "integrity").mkdir()
            (root / "integrity" / "hashes.json").write_text(canonical_json(hashes) + "\n", encoding="utf-8")
            tmp = destination.with_suffix(destination.suffix + ".tmp")
            assert_archive_destination_safe(tmp, [self.path, Path(str(self.path) + "-wal"), Path(str(self.path) + "-shm")])
            try:
                with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                    for rel in ["manifest.json", "database/borion.sqlite", "integrity/hashes.json"]:
                        z.write(root / rel, rel)
                # Never rotate/replace an existing backup until the newly-written temp archive validates.
                validate_borion_archive(tmp)
                os.replace(tmp, destination)
            finally:
                if tmp.exists():
                    tmp.unlink()
        return destination


    def create_managed_backup(self, directory: os.PathLike | str, backup_type: str = "manual", retention: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
        root = Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        safe_type = "".join(ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in str(backup_type or "manual"))[:40] or "manual"
        stamp = time.strftime("%Y%m%d-%H%M%S")
        destination = root / f"{safe_type}-{stamp}-{uuid.uuid4().hex[:8]}.borion"
        self.create_borion_backup(destination, backup_type=safe_type)
        manifest = validate_borion_archive(destination)
        rotation = rotate_managed_backups(root, retention=retention)
        if not destination.exists():
            raise IntegrityError("Newly created backup was unexpectedly removed by rotation")
        return {"path": str(destination), "manifest": manifest, "rotation": rotation}


def create_borion_archive_from_sqlite(database_file: os.PathLike | str, destination: os.PathLike | str, *, backup_type: str = "snapshot") -> Path:
    """Package an already-consistent SQLite file as a verified .borion archive."""
    source, destination = Path(database_file), Path(destination)
    assert_archive_destination_safe(destination, [source, Path(str(source) + "-wal"), Path(str(source) + "-shm")])
    if not source.is_file():
        raise ValidationError("SQLite snapshot file does not exist")
    c = sqlite3.connect(source)
    try:
        row = c.execute("PRAGMA integrity_check").fetchone()
        if not row or row[0] != "ok":
            raise IntegrityError("SQLite snapshot integrity_check failed")
        if list(c.execute("PRAGMA foreign_key_check")):
            raise IntegrityError("SQLite snapshot foreign_key_check failed")
        tables = {str(r[0]) for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        schema_version = 0
        if "schema_migrations" in tables:
            r = c.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            schema_version = int(r[0] or 0)
        profile_count = c.execute("SELECT COUNT(*) FROM profiles").fetchone()[0] if "profiles" in tables else 0
        tx_count = c.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] if "transactions" in tables else 0
        normalized_count = c.execute("SELECT COUNT(*) FROM normalized_entities").fetchone()[0] if "normalized_entities" in tables else 0
        by_collection = {r[0]: r[1] for r in c.execute("SELECT collection_path,COUNT(*) FROM normalized_entities GROUP BY collection_path ORDER BY collection_path")} if "normalized_entities" in tables else {}
        integrity_policy_version = 1
        if profile_count == 0:
            integrity_policy_version = BACKUP_INTEGRITY_POLICY_VERSION
        elif "app_meta" in tables and all(table in tables for table in DERIVED_INDEX_TABLE_ORDERS):
            all_tracked = True
            for pid, payload_sha in c.execute("SELECT profile_id,sha256 FROM profile_payloads ORDER BY profile_id"):
                meta = read_derived_index_fingerprint_meta_conn(c, str(pid))
                if meta is None:
                    all_tracked = False
                    continue
                if int(meta.get("version") or 0) != DERIVED_INDEX_FINGERPRINT_VERSION:
                    raise IntegrityError(f"Unsupported derived index fingerprint version for profile {pid}")
                if str(meta.get("payloadSha256") or "") != str(payload_sha):
                    raise IntegrityError(f"Derived index fingerprint is linked to the wrong payload: {pid}")
                actual_derived = compute_derived_index_fingerprint_conn(c, str(pid))
                if str(meta.get("derivedSha256") or "") != actual_derived:
                    raise IntegrityError(f"SQLite snapshot contains derived index drift: {pid}")
            if all_tracked:
                integrity_policy_version = BACKUP_INTEGRITY_POLICY_VERSION
    finally:
        c.close()
    db_hash = sha256_file(source)
    manifest = {
        "format": "borion-desktop-backup",
        "formatVersion": BACKUP_FORMAT_VERSION,
        "schemaVersion": schema_version,
        "integrityPolicyVersion": integrity_policy_version,
        "createdAt": int(time.time() * 1000),
        "backupType": str(backup_type or "snapshot"),
        "database": {"path": "database/borion.sqlite", "sha256": db_hash, "size": source.stat().st_size},
        "profileCount": profile_count,
        "recordCounts": {"transactions": tx_count, "normalizedEntities": normalized_count, "byCollection": by_collection},
    }
    manifest_bytes = (canonical_json(manifest) + "\n").encode("utf-8")
    hashes = {"manifest.json": sha256_bytes(manifest_bytes), "database/borion.sqlite": db_hash}
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_suffix(destination.suffix + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            z.writestr("manifest.json", manifest_bytes)
            z.write(source, "database/borion.sqlite")
            z.writestr("integrity/hashes.json", canonical_json(hashes) + "\n")
        os.replace(tmp, destination)
    finally:
        if tmp.exists():
            tmp.unlink()
    validate_borion_archive(destination)
    return destination


def rotate_managed_backups(directory: os.PathLike | str, retention: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    """Rotate only VALID Borion backups by backupType; invalid files are never deleted.

    Manual backups are unlimited unless explicitly listed in retention. Unknown
    backup types are also preserved. This keeps rotation from becoming a data-loss
    mechanism when a file is damaged or was copied into the backup folder manually.
    """
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    policy = {"daily": 14, "weekly": 8, "monthly": 24, "pre-update": 5, "pre-import": 5, "pre-migration": 5, "pre-restore": 5, "pre-profile-delete": 5}
    if retention:
        for key, value in retention.items():
            policy[str(key)] = max(0, int(value))
    valid: list[tuple[Path, Dict[str, Any]]] = []
    invalid: list[Dict[str, str]] = []
    for file in sorted(root.glob("*.borion")):
        try:
            valid.append((file, validate_borion_archive(file)))
        except Exception as exc:
            invalid.append({"path": str(file), "error": str(exc)})
    groups: Dict[str, list[tuple[Path, Dict[str, Any]]]] = {}
    for file, manifest in valid:
        groups.setdefault(str(manifest.get("backupType") or "unknown"), []).append((file, manifest))
    deleted: list[str] = []
    kept: list[str] = []
    for backup_type, items in groups.items():
        items.sort(key=lambda pair: (int(pair[1].get("createdAt") or 0), pair[0].name), reverse=True)
        if backup_type not in policy:
            kept.extend(str(file) for file, _ in items)
            continue
        limit = policy[backup_type]
        for index, (file, _manifest) in enumerate(items):
            if index < limit:
                kept.append(str(file))
            else:
                file.unlink()
                deleted.append(str(file))
    return {"kept": sorted(kept), "deleted": sorted(deleted), "invalidPreserved": invalid, "policy": policy}


def _validate_zip_member(info: zipfile.ZipInfo) -> None:
    name = info.filename.replace("\\", "/")
    p = PurePosixPath(name)
    drive_prefixed = len(name) >= 3 and name[0].isalpha() and name[1:3] == ":/"
    if not name or "\x00" in name or name.startswith("/") or drive_prefixed or ".." in p.parts:
        raise ValidationError("Unsafe archive path")
    # Unix symlink file type bits.
    mode = (info.external_attr >> 16) & 0xFFFF
    if (mode & 0o170000) == 0o120000:
        raise ValidationError("Symlink entries are not allowed")
    if info.file_size > MAX_SINGLE_FILE:
        raise ValidationError("Archive member too large")
    if info.compress_size > 0 and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO:
        raise ValidationError("Suspicious compression ratio")


EXECUTABLE_ARCHIVE_SUFFIXES = {".exe", ".dll", ".msi", ".bat", ".cmd", ".ps1", ".scr", ".com"}
NESTED_ARCHIVE_SUFFIXES = {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"}


def load_legacy_backup_archive(path: os.PathLike | str) -> Dict[str, Any]:
    """Read a legacy ZIP by content and return one recognized Borion payload.

    No archive member is extracted to disk. A file is accepted only if its JSON
    content passes Borion's account-backup structural validation; the .zip name
    alone never makes it trusted.
    """
    path = Path(path)
    if not zipfile.is_zipfile(path):
        raise ValidationError("Legacy archive is not a ZIP container")
    candidates: list[tuple[str, Dict[str, Any]]] = []
    with zipfile.ZipFile(path, "r") as z:
        infos = z.infolist()
        if len(infos) > MAX_ARCHIVE_FILES:
            raise ValidationError("Too many archive entries")
        total = 0
        seen_names: set[str] = set()
        for info in infos:
            _validate_zip_member(info)
            normalized_name = info.filename.replace("\\", "/").casefold()
            if normalized_name in seen_names:
                raise ValidationError("Archive contains duplicate/ambiguous member names")
            seen_names.add(normalized_name)
            total += info.file_size
            if total > MAX_ARCHIVE_UNCOMPRESSED:
                raise ValidationError("Archive too large")
            suffix = Path(info.filename).suffix.lower()
            if suffix in EXECUTABLE_ARCHIVE_SUFFIXES:
                raise ValidationError("Executable content is not allowed in a Borion backup archive")
            if suffix in NESTED_ARCHIVE_SUFFIXES:
                raise ValidationError("Nested archives are not allowed")
            if info.is_dir() or suffix != ".json":
                continue
            try:
                raw = z.read(info)
                obj = strict_json_loads(raw.decode("utf-8-sig"), label=f"Legacy backup JSON {info.filename}")
                normalized, detected = normalize_legacy_json(obj)
            except (UnicodeDecodeError, ValidationError):
                continue
            candidates.append((info.filename, obj, normalized, detected))
    if not candidates:
        raise ValidationError("No recognized Borion account backup JSON found in archive")
    if len(candidates) > 1:
        # Multiple valid snapshots are ambiguous; never guess which one should
        # replace the financial database.
        hashes = {sha256_bytes(canonical_json(normalized).encode("utf-8")) for _, _, normalized, _ in candidates}
        if len(hashes) > 1:
            raise ValidationError("Archive contains multiple different Borion backups")
    return copy.deepcopy(candidates[0][1])


def _libarchive_rar_capability() -> Dict[str, Any]:
    """Probe libarchive dynamically without adding a Python package dependency.

    The Desktop proof keeps this optional: RAR method 0 (Store) can be read by
    rarfile itself, while compressed RAR/RAR5 may use libarchive when present.
    """
    try:
        import ctypes
        import ctypes.util
        lib_name = ctypes.util.find_library("archive")
        if not lib_name:
            return {"available": False, "library": None, "version": None, "reason": "libarchive not found"}
        lib = ctypes.CDLL(lib_name)
        lib.archive_version_string.argtypes = []
        lib.archive_version_string.restype = ctypes.c_char_p
        version_raw = lib.archive_version_string()
        version = version_raw.decode("utf-8", "replace") if version_raw else None
        # Both symbols are present in current libarchive builds that advertise
        # RAR/RAR5 readers. We keep the exact symbol result in diagnostics.
        rar = hasattr(lib, "archive_read_support_format_rar")
        rar5 = hasattr(lib, "archive_read_support_format_rar5")
        if not (rar or rar5):
            return {"available": False, "library": lib_name, "version": version, "reason": "libarchive has no RAR reader symbols"}
        return {"available": True, "library": lib_name, "version": version, "rar": rar, "rar5": rar5, "reason": None}
    except Exception as exc:
        return {"available": False, "library": None, "version": None, "reason": str(exc)}


def rar_import_capability() -> Dict[str, Any]:
    """Report RAR read capability without pretending an external tool is required.

    `rarfile` can safely read unencrypted method-0 (Store) members directly.
    Compressed members need either a working external extractor or libarchive.
    Capability is therefore split explicitly between stored and compressed RAR.
    """
    try:
        import rarfile  # type: ignore
    except Exception as exc:
        return {
            "available": False,
            "parser": None,
            "storedAvailable": False,
            "compressedAvailable": False,
            "backend": None,
            "libarchive": _libarchive_rar_capability(),
            "reason": f"rarfile unavailable: {exc}",
        }

    parser = f"rarfile {getattr(rarfile, '__version__', '')}".strip()
    external_backend = None
    external_error = None
    try:
        tool = rarfile.tool_setup()
        external_backend = getattr(tool, "open_cmd", None) or getattr(tool, "check_cmd", None) or str(tool)
    except Exception as exc:
        external_error = str(exc)
    libarchive = _libarchive_rar_capability()
    compressed = bool(external_backend or libarchive.get("available"))
    reason = None if compressed else (external_error or libarchive.get("reason") or "No compressed-RAR backend")
    return {
        # At least stored method-0 RAR is usable whenever rarfile is present.
        "available": True,
        "parser": parser,
        "storedAvailable": True,
        "compressedAvailable": compressed,
        "backend": str(external_backend) if external_backend else (libarchive.get("library") if libarchive.get("available") else "rarfile-native-store"),
        "externalBackend": str(external_backend) if external_backend else None,
        "libarchive": libarchive,
        "reason": reason,
    }


def _read_rar_members_libarchive(path: Path, wanted_casefold: set[str]) -> Dict[str, bytes]:
    """Read selected RAR members sequentially with libarchive via ctypes.

    Archive *inventory and policy* are still validated by rarfile first. This
    function is only a decompression engine, and accepts only already-approved
    casefolded member names. No member is ever extracted to disk.
    """
    import ctypes
    import ctypes.util

    lib_name = ctypes.util.find_library("archive")
    if not lib_name:
        raise ValidationError("libarchive unavailable for compressed RAR")
    lib = ctypes.CDLL(lib_name)
    c_void_p = ctypes.c_void_p
    lib.archive_read_new.argtypes = []
    lib.archive_read_new.restype = c_void_p
    lib.archive_read_support_filter_all.argtypes = [c_void_p]
    lib.archive_read_support_filter_all.restype = ctypes.c_int
    for sym in ("archive_read_support_format_rar", "archive_read_support_format_rar5"):
        if hasattr(lib, sym):
            fn = getattr(lib, sym)
            fn.argtypes = [c_void_p]
            fn.restype = ctypes.c_int
    lib.archive_read_open_filename.argtypes = [c_void_p, ctypes.c_char_p, ctypes.c_size_t]
    lib.archive_read_open_filename.restype = ctypes.c_int
    lib.archive_read_next_header.argtypes = [c_void_p, ctypes.POINTER(c_void_p)]
    lib.archive_read_next_header.restype = ctypes.c_int
    lib.archive_read_data.argtypes = [c_void_p, c_void_p, ctypes.c_size_t]
    lib.archive_read_data.restype = ctypes.c_ssize_t
    lib.archive_read_data_skip.argtypes = [c_void_p]
    lib.archive_read_data_skip.restype = ctypes.c_int
    lib.archive_read_free.argtypes = [c_void_p]
    lib.archive_read_free.restype = ctypes.c_int
    lib.archive_error_string.argtypes = [c_void_p]
    lib.archive_error_string.restype = ctypes.c_char_p
    lib.archive_entry_pathname.argtypes = [c_void_p]
    lib.archive_entry_pathname.restype = ctypes.c_char_p

    archive = lib.archive_read_new()
    if not archive:
        raise ValidationError("libarchive could not allocate reader")

    def err(prefix: str) -> ValidationError:
        raw = lib.archive_error_string(archive)
        detail = raw.decode("utf-8", "replace") if raw else "unknown libarchive error"
        return ValidationError(f"{prefix}: {detail}")

    try:
        lib.archive_read_support_filter_all(archive)
        enabled = 0
        for sym in ("archive_read_support_format_rar", "archive_read_support_format_rar5"):
            if hasattr(lib, sym):
                rc = getattr(lib, sym)(archive)
                if rc >= -20:  # ARCHIVE_WARN or better means reader registered.
                    enabled += 1
        if not enabled:
            raise ValidationError("libarchive has no usable RAR reader")
        rc = lib.archive_read_open_filename(archive, os.fsencode(str(path)), 1024 * 64)
        if rc != 0:  # ARCHIVE_OK
            raise err("libarchive could not open RAR")
        found: Dict[str, bytes] = {}
        entry = c_void_p()
        buf = ctypes.create_string_buffer(1024 * 1024)
        while True:
            rc = lib.archive_read_next_header(archive, ctypes.byref(entry))
            if rc == 1:  # ARCHIVE_EOF
                break
            if rc != 0:
                raise err("libarchive could not read RAR header")
            raw_name = lib.archive_entry_pathname(entry)
            name = raw_name.decode("utf-8", "replace") if raw_name else ""
            normalized = _validate_generic_archive_name(name).casefold()
            if normalized not in wanted_casefold:
                skip_rc = lib.archive_read_data_skip(archive)
                if skip_rc < -20:
                    raise err("libarchive could not skip RAR member")
                continue
            if normalized in found:
                raise ValidationError("RAR decompressor returned duplicate/ambiguous member names")
            chunks: list[bytes] = []
            size = 0
            while True:
                n = int(lib.archive_read_data(archive, buf, len(buf)))
                if n == 0:
                    break
                if n < 0:
                    raise err("libarchive failed while reading RAR member")
                size += n
                if size > MAX_SINGLE_FILE:
                    raise ValidationError("Archive member too large")
                chunks.append(bytes(buf.raw[:n]))
            found[normalized] = b"".join(chunks)
        missing = wanted_casefold - set(found)
        if missing:
            raise ValidationError(f"libarchive did not return approved RAR member(s): {sorted(missing)!r}")
        return found
    finally:
        lib.archive_read_free(archive)


def _validate_generic_archive_name(name: str) -> str:
    normalized = str(name or "").replace("\\", "/")
    p = PurePosixPath(normalized)
    drive_prefixed = len(normalized) >= 3 and normalized[0].isalpha() and normalized[1:3] == ":/"
    if not normalized or "\x00" in normalized or normalized.startswith("/") or drive_prefixed or ".." in p.parts:
        raise ValidationError("Unsafe archive path")
    return normalized


def load_legacy_rar_archive(path: os.PathLike | str) -> Dict[str, Any]:
    """Read a RAR legacy backup by content, fail-closed and without extraction.

    Inventory/policy comes from rarfile. Method-0 members are read directly by
    rarfile; compressed members use a real external backend when configured or
    the optional libarchive reader. The WebView never chooses an extractor path.
    """
    path = Path(path)
    try:
        import rarfile  # type: ignore
        import zlib
    except Exception as exc:
        raise ValidationError(f"RAR parser unavailable: {exc}") from exc
    if not rarfile.is_rarfile(str(path)):
        raise ValidationError("Legacy archive is not a RAR container")
    capability = rar_import_capability()
    if not capability.get("storedAvailable"):
        raise ValidationError(f"RAR parser unavailable: {capability.get('reason') or 'unknown'}")

    candidates: list[tuple[str, Dict[str, Any], Dict[str, Any], Dict[str, Any]]] = []
    try:
        with rarfile.RarFile(str(path)) as r:
            infos = r.infolist()
            if len(infos) > MAX_ARCHIVE_FILES:
                raise ValidationError("Too many archive entries")
            total = 0
            seen_names: set[str] = set()
            json_infos: list[tuple[str, str, Any]] = []
            compressed_wanted: set[str] = set()

            for info in infos:
                name = _validate_generic_archive_name(getattr(info, "filename", ""))
                folded_name = name.casefold()
                if folded_name in seen_names:
                    raise ValidationError("RAR contains duplicate/ambiguous member names")
                seen_names.add(folded_name)
                is_dir = bool(info.isdir()) if hasattr(info, "isdir") else name.endswith("/")
                if is_dir:
                    continue
                if hasattr(info, "is_symlink") and info.is_symlink():
                    raise ValidationError("Symlink entries are not allowed")
                if getattr(info, "file_redir", None):
                    raise ValidationError("RAR redirection/link entries are not allowed")
                if hasattr(info, "needs_password") and info.needs_password():
                    raise ValidationError("Encrypted/password-protected RAR entries are not supported")
                if hasattr(info, "is_file") and not info.is_file():
                    raise ValidationError("Special RAR entries are not allowed")
                file_size = int(getattr(info, "file_size", 0) or 0)
                compress_size = int(getattr(info, "compress_size", 0) or 0)
                if file_size < 0 or compress_size < 0:
                    raise ValidationError("Invalid RAR member size")
                if file_size > MAX_SINGLE_FILE:
                    raise ValidationError("Archive member too large")
                if compress_size > 0 and file_size / compress_size > MAX_COMPRESSION_RATIO:
                    raise ValidationError("Suspicious compression ratio")
                total += file_size
                if total > MAX_ARCHIVE_UNCOMPRESSED:
                    raise ValidationError("Archive too large")
                suffix = Path(name).suffix.lower()
                if suffix in EXECUTABLE_ARCHIVE_SUFFIXES:
                    raise ValidationError("Executable content is not allowed in a Borion backup archive")
                if suffix in NESTED_ARCHIVE_SUFFIXES:
                    raise ValidationError("Nested archives are not allowed")
                if suffix != ".json":
                    continue
                json_infos.append((name, folded_name, info))
                if int(getattr(info, "compress_type", -1)) != int(rarfile.RAR_M0):
                    compressed_wanted.add(folded_name)

            decompressed: Dict[str, bytes] = {}
            if compressed_wanted:
                if capability.get("externalBackend"):
                    # External backend is allowed only as configured by rarfile;
                    # each member is still independently CRC-checked below.
                    pass
                elif capability.get("libarchive", {}).get("available"):
                    decompressed = _read_rar_members_libarchive(path, compressed_wanted)
                else:
                    raise ValidationError(
                        "RAR contains compressed JSON but no compressed-RAR backend is available"
                    )

            for name, folded_name, info in json_infos:
                try:
                    if folded_name in decompressed:
                        raw = decompressed[folded_name]
                    else:
                        raw = r.read(info)
                except Exception as exc:
                    raise ValidationError(f"RAR member could not be read safely: {name}: {exc}") from exc
                expected_size = int(getattr(info, "file_size", len(raw)) or 0)
                if len(raw) != expected_size:
                    raise ValidationError(f"RAR member size mismatch: {name}")
                expected_crc = getattr(info, "CRC", None)
                if expected_crc is not None:
                    actual_crc = zlib.crc32(raw) & 0xFFFFFFFF
                    if int(expected_crc) & 0xFFFFFFFF != actual_crc:
                        raise ValidationError(f"RAR member CRC mismatch: {name}")
                try:
                    obj = strict_json_loads(raw.decode("utf-8-sig"), label=f"Legacy backup JSON {name}")
                    normalized, detected = normalize_legacy_json(obj)
                except (UnicodeDecodeError, ValidationError):
                    # A RAR may contain unrelated JSON; only structurally valid
                    # Borion roots become import candidates.
                    continue
                candidates.append((name, obj, normalized, detected))
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError(f"RAR could not be read safely: {exc}") from exc

    if not candidates:
        raise ValidationError("No recognized Borion backup JSON found in RAR archive")
    if len(candidates) > 1:
        hashes = {sha256_bytes(canonical_json(normalized).encode("utf-8")) for _, _, normalized, _ in candidates}
        if len(hashes) > 1:
            raise ValidationError("RAR contains multiple different Borion backups")
    return copy.deepcopy(candidates[0][1])


def load_legacy_backup_file(path: os.PathLike | str) -> Dict[str, Any]:
    """Content-based dispatcher for JSON / ZIP / RAR legacy inputs."""
    path = Path(path)
    if not path.is_file():
        raise ValidationError("Legacy backup file does not exist")
    if zipfile.is_zipfile(path):
        return load_legacy_backup_archive(path)
    # Detect RAR by signature/header parser, not extension.
    try:
        import rarfile  # type: ignore
        if rarfile.is_rarfile(str(path)):
            return load_legacy_rar_archive(path)
    except Exception:
        pass
    if path.stat().st_size > MAX_SINGLE_FILE:
        raise ValidationError("Legacy JSON file too large")
    try:
        payload = strict_json_loads(path.read_text(encoding="utf-8-sig"), label="Legacy backup JSON")
    except UnicodeDecodeError as exc:
        raise ValidationError("File is not a recognized Borion JSON/ZIP/RAR backup") from exc
    normalize_legacy_json(payload)
    return payload


def preview_legacy_backup_file(path: os.PathLike | str) -> Dict[str, Any]:
    payload = load_legacy_backup_file(path)
    return build_legacy_import_preview(payload)


def import_legacy_backup_file(path: os.PathLike | str, database: BorionDatabase, failure_injector: Optional[Callable[[str], None]] = None) -> ImportReport:
    payload = load_legacy_backup_file(path)
    result = database.import_legacy_json(payload, failure_injector=failure_injector)
    return result["report"]


def import_legacy_backup_archive(path: os.PathLike | str, database: BorionDatabase, failure_injector: Optional[Callable[[str], None]] = None) -> ImportReport:
    payload = load_legacy_backup_archive(path)
    result = database.import_legacy_json(payload, failure_injector=failure_injector)
    return result["report"]


def validate_borion_archive(path: os.PathLike | str) -> Dict[str, Any]:
    """Validate a .borion archive without loading the SQLite database into RAM."""
    path = Path(path)
    expected = {"manifest.json", "database/borion.sqlite", "integrity/hashes.json"}
    temp_name: Optional[str] = None
    try:
        with zipfile.ZipFile(path, "r") as z:
            infos = z.infolist()
            if len(infos) > MAX_ARCHIVE_FILES:
                raise ValidationError("Too many archive entries")
            total = 0
            names = set()
            folded_names: set[str] = set()
            for i in infos:
                _validate_zip_member(i)
                normalized_name = i.filename.replace("\\", "/")
                folded = normalized_name.casefold()
                if folded in folded_names:
                    raise ValidationError(".borion contains duplicate/ambiguous member names")
                folded_names.add(folded)
                total += i.file_size
                names.add(normalized_name)
            if total > MAX_ARCHIVE_UNCOMPRESSED:
                raise ValidationError("Archive too large")
            if names != expected:
                raise ValidationError("Unexpected or missing backup files")
            manifest_raw = z.read("manifest.json")
            hashes_raw = z.read("integrity/hashes.json")
            manifest = strict_json_loads(manifest_raw, label=".borion manifest")
            hashes = strict_json_loads(hashes_raw, label=".borion hashes")
            if not isinstance(manifest, dict) or not isinstance(hashes, dict):
                raise ValidationError("Invalid .borion metadata JSON")
            if manifest.get("format") != "borion-desktop-backup" or manifest.get("formatVersion") != BACKUP_FORMAT_VERSION:
                raise ValidationError("Unsupported .borion format")
            database_meta = manifest.get("database")
            if not isinstance(database_meta, dict) or database_meta.get("path") != "database/borion.sqlite":
                raise ValidationError("Unsupported .borion database member path")
            try:
                archive_schema = int(manifest.get("schemaVersion") or 0)
            except (TypeError, ValueError):
                raise ValidationError("Invalid .borion schema version")
            if archive_schema > SCHEMA_VERSION:
                raise ValidationError(f"Backup schema {archive_schema} is newer than supported schema {SCHEMA_VERSION}")
            try:
                integrity_policy_version = int(manifest.get("integrityPolicyVersion") or 1)
            except (TypeError, ValueError):
                raise ValidationError("Invalid .borion integrity policy version")
            if integrity_policy_version < 1 or integrity_policy_version > BACKUP_INTEGRITY_POLICY_VERSION:
                raise ValidationError(f"Unsupported .borion integrity policy version: {integrity_policy_version}")
            if hashes.get("manifest.json") != sha256_bytes(manifest_raw):
                raise IntegrityError("Manifest hash mismatch")
            with tempfile.NamedTemporaryFile(prefix="borion_validate_", suffix=".sqlite", delete=False) as f:
                temp_name = f.name
            streamed = stream_zip_member_to_file(z, "database/borion.sqlite", temp_name)
            db_hash = str(streamed["sha256"])
            db_size = int(streamed["size"])
            if hashes.get("database/borion.sqlite") != db_hash:
                raise IntegrityError("Database hash mismatch")
            if database_meta.get("sha256") != db_hash:
                raise IntegrityError("Manifest database hash mismatch")
            if int(database_meta.get("size", -1)) != db_size:
                raise IntegrityError("Database size mismatch")

        c = sqlite3.connect(temp_name)
        try:
            row = c.execute("PRAGMA integrity_check").fetchone()
            if not row or row[0] != "ok":
                raise IntegrityError("SQLite integrity_check failed")
            if list(c.execute("PRAGMA foreign_key_check")):
                raise IntegrityError("SQLite foreign_key_check failed")
            tables = {str(r[0]) for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required_tables = {"schema_migrations", "profiles", "profile_payloads", "transactions", "normalized_entities"}
            missing_tables = sorted(required_tables - tables)
            if missing_tables:
                raise IntegrityError(f"Backup database missing required tables: {', '.join(missing_tables)}")
            db_schema_row = c.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            db_schema = int(db_schema_row[0] or 0) if db_schema_row else 0
            if db_schema != archive_schema:
                raise IntegrityError(f"Backup manifest/database schema mismatch: manifest={archive_schema} database={db_schema}")
            actual_profile_count = int(c.execute("SELECT COUNT(*) FROM profiles").fetchone()[0])
            actual_tx_count = int(c.execute("SELECT COUNT(*) FROM transactions").fetchone()[0])
            actual_normalized = int(c.execute("SELECT COUNT(*) FROM normalized_entities").fetchone()[0])
            actual_by_collection = {str(r[0]): int(r[1]) for r in c.execute(
                "SELECT collection_path,COUNT(*) FROM normalized_entities GROUP BY collection_path ORDER BY collection_path"
            )}
            declared_counts = manifest.get("recordCounts") or {}
            try:
                declared_profile_count = int(manifest.get("profileCount"))
                declared_tx_count = int(declared_counts.get("transactions"))
                declared_normalized = int(declared_counts.get("normalizedEntities"))
                declared_by_collection = {str(k): int(v) for k, v in dict(declared_counts.get("byCollection") or {}).items()}
            except (TypeError, ValueError):
                raise IntegrityError("Backup manifest record counts are invalid")
            if declared_profile_count != actual_profile_count:
                raise IntegrityError(f"Backup profileCount mismatch: manifest={declared_profile_count} database={actual_profile_count}")
            if declared_tx_count != actual_tx_count:
                raise IntegrityError(f"Backup transaction count mismatch: manifest={declared_tx_count} database={actual_tx_count}")
            if declared_normalized != actual_normalized:
                raise IntegrityError(f"Backup normalized entity count mismatch: manifest={declared_normalized} database={actual_normalized}")
            if declared_by_collection != actual_by_collection:
                raise IntegrityError("Backup per-collection counts do not match database contents")
            payload_rows = list(c.execute("SELECT profile_id,raw_json,sha256 FROM profile_payloads ORDER BY profile_id"))
            payload_ids = {str(r[0]) for r in payload_rows}
            profile_ids = {str(r[0]) for r in c.execute("SELECT id FROM profiles")}
            if payload_ids != profile_ids:
                raise IntegrityError("Backup profile/payload sets do not match")
            for pid, raw_json, expected_payload_sha in payload_rows:
                raw = str(raw_json)
                actual_payload_sha = sha256_bytes(raw.encode("utf-8"))
                if actual_payload_sha != str(expected_payload_sha):
                    raise IntegrityError(f"Backup canonical profile payload hash mismatch: {pid}")
                payload_obj = strict_json_loads(raw, label=f"Backup profile payload {pid}", error_cls=IntegrityError)
                if not isinstance(payload_obj, dict):
                    raise IntegrityError(f"Backup profile payload is not an object: {pid}")
                try:
                    recanonical = canonical_json(payload_obj)
                except ValidationError as exc:
                    raise IntegrityError(f"Backup profile payload is not canonical JSON: {pid}") from exc
                if recanonical != raw:
                    raise IntegrityError(f"Backup profile payload is not canonical JSON: {pid}")
            if integrity_policy_version >= 2:
                if not all(table in tables for table in DERIVED_INDEX_TABLE_ORDERS):
                    raise IntegrityError("Backup integrity policy requires complete derived index tables")
                payload_sha_by_id = {str(pid): str(expected_sha) for pid, _raw, expected_sha in payload_rows}
                for pid in sorted(payload_ids):
                    meta = read_derived_index_fingerprint_meta_conn(c, pid)
                    if meta is None:
                        raise IntegrityError(f"Backup is missing derived index fingerprint: {pid}")
                    if int(meta.get("version") or 0) != DERIVED_INDEX_FINGERPRINT_VERSION:
                        raise IntegrityError(f"Backup has unsupported derived index fingerprint version: {pid}")
                    if str(meta.get("payloadSha256") or "") != payload_sha_by_id[pid]:
                        raise IntegrityError(f"Backup derived index fingerprint payload link mismatch: {pid}")
                    actual_derived = compute_derived_index_fingerprint_conn(c, pid)
                    if str(meta.get("derivedSha256") or "") != actual_derived:
                        raise IntegrityError(f"Backup derived SQLite index fingerprint mismatch: {pid}")
        finally:
            c.close()
        return manifest
    finally:
        if temp_name:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass


def restore_borion_archive(path: os.PathLike | str, target_database: os.PathLike | str, pre_restore_dir: Optional[os.PathLike | str] = None) -> Path:
    """Restore a verified .borion with mandatory rollback material for existing DBs.

    Existing main/WAL/SHM files are quarantined before replacement. A failed
    replace or failed post-restore integrity check restores the exact previous file
    set. A valid .borion pre-restore backup is mandatory whenever a target exists.
    """
    path, target = Path(path), Path(target_database)
    incoming_manifest = validate_borion_archive(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    incoming_size = int((incoming_manifest.get("database") or {}).get("size") or 0)
    existing_size = int(target.stat().st_size) if target.exists() else 0
    # Staging + rollback material + final replacement all need room at once.
    ensure_free_space(target.parent, max(16 * 1024 * 1024, incoming_size * 2 + existing_size * 2), operation="Borion restore")
    pre_backup_path: Optional[Path] = None

    if target.exists():
        if pre_restore_dir is None:
            raise ValidationError("Existing database restore requires a pre-restore backup directory")
        pre = Path(pre_restore_dir)
        pre.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        pre_backup_path = pre / f"pre-restore-{stamp}-{uuid.uuid4().hex[:8]}.borion"
        with tempfile.NamedTemporaryFile(prefix="borion_pre_restore_", suffix=".sqlite", delete=False) as f:
            snapshot_path = Path(f.name)
        try:
            src = sqlite3.connect(target)
            dst = sqlite3.connect(snapshot_path)
            try:
                src.backup(dst)
            finally:
                src.close(); dst.close()
            create_borion_archive_from_sqlite(snapshot_path, pre_backup_path, backup_type="pre-restore")
            validate_borion_archive(pre_backup_path)
        finally:
            if snapshot_path.exists():
                snapshot_path.unlink()

    with tempfile.TemporaryDirectory(prefix="borion_restore_") as td:
        staged = Path(td) / "borion.sqlite"
        with zipfile.ZipFile(path, "r") as z:
            streamed = stream_zip_member_to_file(z, "database/borion.sqlite", staged)
        expected_db = incoming_manifest.get("database") or {}
        if str(streamed["sha256"]) != str(expected_db.get("sha256") or "") or int(streamed["size"]) != int(expected_db.get("size") or -1):
            raise IntegrityError("Backup changed between validation and restore staging")
        c = sqlite3.connect(staged)
        try:
            row = c.execute("PRAGMA integrity_check").fetchone()
            if not row or row[0] != "ok":
                raise IntegrityError("Staged database invalid")
            if list(c.execute("PRAGMA foreign_key_check")):
                raise IntegrityError("Staged database foreign_key_check failed")
        finally:
            c.close()

        tmp = target.with_suffix(target.suffix + ".restore.tmp")
        token = uuid.uuid4().hex[:10]
        original_paths = [target, Path(str(target) + "-wal"), Path(str(target) + "-shm")]
        quarantined: list[tuple[Path, Path]] = []
        installed_new = False
        try:
            shutil.copy2(staged, tmp)
            for original in original_paths:
                if not original.exists():
                    continue
                quarantine = original.with_name(original.name + f".restore-old-{token}")
                os.replace(original, quarantine)
                quarantined.append((original, quarantine))
            os.replace(tmp, target)
            installed_new = True
            chk = sqlite3.connect(target)
            try:
                row = chk.execute("PRAGMA integrity_check").fetchone()
                if not row or row[0] != "ok":
                    raise IntegrityError("Post-restore SQLite integrity_check failed")
                if list(chk.execute("PRAGMA foreign_key_check")):
                    raise IntegrityError("Post-restore SQLite foreign_key_check failed")
            finally:
                chk.close()
            # Only after the new DB passes integrity do we discard old main/WAL/SHM.
            for _original, quarantine in quarantined:
                if quarantine.exists():
                    quarantine.unlink()
        except Exception:
            # Roll back exact old main/WAL/SHM file set if any part of replace fails.
            if installed_new and target.exists():
                target.unlink()
            for original, quarantine in reversed(quarantined):
                if quarantine.exists():
                    if original.exists():
                        original.unlink()
                    os.replace(quarantine, original)
            raise
        finally:
            if tmp.exists():
                tmp.unlink()
            # Quarantine files should never survive success/failure cleanup.
            for original, quarantine in quarantined:
                if quarantine.exists() and not original.exists():
                    os.replace(quarantine, original)
    return target

# Purpose-specific IPC surface for the future native bridge. The WebView never
# receives SQL/filesystem primitives. These names are stable prototype contracts;
# a Rust/Tauri host can implement the same contract after the Python proof is retired.
IPC_FIXED_COMMANDS: tuple[str, ...] = (
    "desktop_load_account",
    "desktop_health_check",
    "desktop_audit_references",
    "desktop_save_profile",
    "desktop_save_profiles",
    "desktop_save_config",
    "desktop_create_profile",
    "desktop_delete_profile",
    "desktop_list_deleted_profiles",
    "desktop_restore_deleted_profile",
    "desktop_apply_compound",
    "desktop_list_compound_operations",
    "desktop_create_backup",
)

IPC_ENTITY_COMMANDS: Dict[str, tuple[str, ...]] = {
    "transaction": ("transacoes",),
    "account": ("contas",),
    "card": ("cartoes",),
    "fixed_expense": ("fixas",),
    "boleto": ("boletos",),
    "transfer": ("transferencias",),
    "goal": ("metas",),
    "subscription": ("assinaturas",),
    "reserve_box": ("reservas", "boxes"),
    "reserve_move": ("reservas", "moves"),
    "check": ("cheques", "items"),
}


_IPC_MAX_SAFE_INTEGER = 9_007_199_254_740_991


def _ipc_required_string(payload: Dict[str, Any], key: str, command: str, *, max_length: int = 256) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value or len(value) > max_length:
        raise ValidationError(f"{command} requires {key} as a non-empty string <= {max_length} chars")
    return value


def _ipc_required_revision(payload: Dict[str, Any], command: str) -> int:
    if "expectedRevision" not in payload:
        raise ValidationError(f"{command} requires expectedRevision")
    value = payload.get("expectedRevision")
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > _IPC_MAX_SAFE_INTEGER:
        raise ValidationError(f"{command} requires expectedRevision as a non-negative JSON-safe integer")
    return value


def _ipc_optional_limit(payload: Dict[str, Any], command: str, *, default: int, maximum: int) -> int:
    if "limit" not in payload or payload.get("limit") is None:
        return default
    value = payload.get("limit")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > maximum:
        raise ValidationError(f"{command} requires limit as an integer from 1 to {maximum}")
    return value


def dispatch_desktop_command(
    db: BorionDatabase,
    command: str,
    payload: Optional[Dict[str, Any]] = None,
    *,
    profile_delete_backup_dir: Optional[os.PathLike | str] = None,
    manual_backup_dir: Optional[os.PathLike | str] = None,
) -> Dict[str, Any]:
    """Execute the narrow Desktop IPC contract against the prototype core.

    This intentionally has no generic SQL, shell or filesystem command. A native
    host owns paths and dialogs; WebView payloads carry only business objects/ids.
    """
    p = {} if payload is None else payload
    if not isinstance(p, dict):
        raise ValidationError("IPC payload must be an object")

    if command == "desktop_load_account":
        return db.load_account_snapshot()
    if command == "desktop_health_check":
        return db.health_report()
    if command == "desktop_audit_references":
        profile_id = p.get("profileId")
        if profile_id is not None and (not isinstance(profile_id, str) or not profile_id or len(profile_id) > 256):
            raise ValidationError("desktop_audit_references requires profileId as a non-empty string when provided")
        return db.audit_references(profile_id)
    if command == "desktop_save_profile":
        if not isinstance(p.get("data"), dict):
            raise ValidationError("desktop_save_profile requires profileId + data")
        pid = _ipc_required_string(p, "profileId", command)
        expected = _ipc_required_revision(p, command)
        return db.save_profile_data(pid, p["data"], expected_revision=expected)
    if command == "desktop_save_profiles":
        return db.save_profiles(p.get("profiles"))
    if command == "desktop_save_config":
        return db.save_config(p.get("config"))
    if command == "desktop_create_profile":
        profile = p.get("profile")
        if not isinstance(profile, dict):
            raise ValidationError("desktop_create_profile requires profile")
        created = db.create_profile(profile, p.get("data"))
        return {"ok": True, "profile": created, "revision": db.get_profile_revision(str(created["id"]))}
    if command == "desktop_delete_profile":
        if profile_delete_backup_dir is None:
            raise ValidationError("Native profile-delete backup directory is not configured")
        pid = _ipc_required_string(p, "profileId", command)
        expected = _ipc_required_revision(p, command)
        reason = p.get("reason", "user_delete")
        if reason is None:
            reason = "user_delete"
        if not isinstance(reason, str) or len(reason) > 256:
            raise ValidationError("desktop_delete_profile requires reason as a string <= 256 chars")
        result = db.delete_profile(pid, profile_delete_backup_dir, reason=reason or "user_delete", expected_revision=expected)
        return {"ok": True, **result}
    if command == "desktop_list_deleted_profiles":
        limit = _ipc_optional_limit(p, command, default=100, maximum=500)
        verify_profile_id = p.get("verifyProfileId")
        if verify_profile_id is not None and (not isinstance(verify_profile_id, str) or not verify_profile_id or len(verify_profile_id) > 256):
            raise ValidationError("desktop_list_deleted_profiles requires verifyProfileId as a non-empty string when provided")
        return {"ok": True, "items": db.list_deleted_profiles(limit, verify_profile_id=verify_profile_id)}
    if command == "desktop_restore_deleted_profile":
        tombstone_id = _ipc_required_string(p, "tombstoneId", command)
        return db.restore_deleted_profile(tombstone_id)
    if command == "desktop_apply_compound":
        if not isinstance(p.get("operations"), list):
            raise ValidationError("desktop_apply_compound requires profileId + operations")
        pid = _ipc_required_string(p, "profileId", command)
        expected = _ipc_required_revision(p, command)
        kind = p.get("kind", "ui_compound")
        if kind is None:
            kind = "ui_compound"
        if not isinstance(kind, str) or len(kind) > 128:
            raise ValidationError("desktop_apply_compound requires kind as a string <= 128 chars")
        return db.apply_compound_operations(pid, p["operations"], kind=kind or "ui_compound", expected_revision=expected)
    if command == "desktop_list_compound_operations":
        pid = _ipc_required_string(p, "profileId", command)
        limit = _ipc_optional_limit(p, command, default=50, maximum=500)
        return {"ok": True, "operations": db.list_compound_operations(pid, limit)}
    if command == "desktop_create_backup":
        if manual_backup_dir is None:
            raise ValidationError("Native manual-backup directory is not configured")
        # The WebView can request a backup and name a business reason, but it can
        # never supply a filesystem path. Path authority belongs to the native host.
        reason = p.get("reason", "manual")
        if reason is None:
            reason = "manual"
        if not isinstance(reason, str) or len(reason) > 256:
            raise ValidationError("desktop_create_backup requires reason as a string <= 256 chars")
        result = db.create_managed_backup(manual_backup_dir, backup_type=reason or "manual")
        return {"ok": True, **result}

    for entity_name, path in IPC_ENTITY_COMMANDS.items():
        prefix = f"desktop_{entity_name}_"
        if not command.startswith(prefix):
            continue
        action = command[len(prefix):]
        pid = _ipc_required_string(p, "profileId", command)
        expected = _ipc_required_revision(p, command)
        if action == "create":
            item = p.get("item")
            if not isinstance(item, dict):
                raise ValidationError(f"{command} requires item")
            entity = db.create_entity(pid, path, item, id_prefix=entity_name, expected_revision=expected)
            return {"ok": True, "entity": entity, "revision": db.get_profile_revision(pid)}
        if action == "update":
            patch = p.get("patch")
            if not isinstance(patch, dict):
                raise ValidationError(f"{command} requires entityId + patch")
            eid = _ipc_required_string(p, "entityId", command)
            entity = db.update_entity(pid, path, eid, patch, expected_revision=expected)
            return {"ok": True, "entity": entity, "revision": db.get_profile_revision(pid)}
        if action == "delete":
            eid = _ipc_required_string(p, "entityId", command)
            deleted = db.delete_entity(pid, path, eid, expected_revision=expected)
            return {"ok": True, "deleted": bool(deleted), "revision": db.get_profile_revision(pid)}
        raise ValidationError(f"Unsupported entity IPC action: {action}")

    raise ValidationError(f"Unsupported Desktop command: {command}")
