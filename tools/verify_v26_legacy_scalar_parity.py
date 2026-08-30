#!/usr/bin/env python3
from __future__ import annotations
import tempfile
from pathlib import Path
from core.borion_core import BorionDatabase, dispatch_desktop_command

ROOT=Path(__file__).resolve().parents[1]
runtime=(ROOT/'tools/native_tauri_runtime.rs').read_text(encoding='utf-8')
required=[
    'python_or_scalar_string',
    'if !json_truthy(Some(value)){return None;}',
    'keys.iter().find_map(|key| python_or_scalar_string(obj.get(key)))',
    'None|Some(JsonValue::Null)=>empty_profile_data()',
    'legacy_falsey_scalar_fields_match_python_or_fallback_semantics',
]
for token in required:
    if token not in runtime:
        raise SystemExit(f'FAIL — V26 Rust legacy scalar/null parity token missing: {token}')

with tempfile.TemporaryDirectory(prefix='borion_v26_oracle_') as td:
    db=BorionDatabase(Path(td)/'oracle.sqlite')
    try:
        created=dispatch_desktop_command(db,'desktop_create_profile',{'profile':{'id':7,'name':'Legacy'},'data':None})
        if created['profile']['id']!='7' or created['revision']!=1:
            raise SystemExit(f'FAIL — Python create_profile scalar-id/null-data oracle changed: {created}')
        data={
            'contas':[{'id':'a1','nome':False,'name':'Account fallback','banco':0,'bank':'Bank fallback','saldo':0}],
            'reservas':{
                'boxes':[{'id':'rb','nome':False,'name':'Reserve fallback','saldo':0}],
                'moves':[{'id':'rm','boxId':0,'reservaId':'rb','data':False,'date':'2026-01-02','valor':1}],
            },
            'transacoes':[{'id':'t1','tipo':False,'nome':'','descricao':'fallback','data':0,'categoria':False,'valor':1,'accountId':'a1'}],
        }
        dispatch_desktop_command(db,'desktop_save_profile',{'profileId':'7','expectedRevision':1,'data':data})
        tx=db.conn.execute("SELECT kind,name,tx_date,category FROM transactions WHERE profile_id='7' AND id='t1'").fetchone()
        account=db.conn.execute("SELECT name,bank FROM accounts WHERE profile_id='7' AND id='a1'").fetchone()
        reserve=db.conn.execute("SELECT box_id,move_date FROM reserve_moves WHERE profile_id='7' AND id='rm'").fetchone()
        if tuple(tx)!=('', 'fallback', '', ''):
            raise SystemExit(f'FAIL — Python transaction falsey/fallback oracle changed: {tuple(tx)}')
        if tuple(account)!=('Account fallback','Bank fallback'):
            raise SystemExit(f'FAIL — Python account falsey/fallback oracle changed: {tuple(account)}')
        if tuple(reserve)!=('rb','2026-01-02'):
            raise SystemExit(f'FAIL — Python reserve-move falsey/fallback oracle changed: {tuple(reserve)}')
    finally:
        db.close()
print('OK — V26 legacy scalar/null parity: Python oracle falsey `or` semantics and explicit data:null behavior are frozen, and the generated Rust source contains matching compiled regressions.')
