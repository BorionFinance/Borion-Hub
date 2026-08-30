#!/usr/bin/env python3
from __future__ import annotations
import copy, json, statistics, tempfile, time, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from core.borion_core import BorionDatabase
from tests.test_core import sample_backup

COUNT=50_000
RUNS=5

def ms(value): return round(value*1000,3)

def main():
    with tempfile.TemporaryDirectory(prefix='borion_bench_50k_') as td:
        db_path=Path(td)/'benchmark.sqlite'
        payload=sample_backup()
        tx=[]
        for i in range(COUNT):
            tx.append({
                'id':f'bench_tx_{i:06d}', 'tipo':'variavel', 'nome':f'Compra {i}',
                'data':f'2026-{(i%12)+1:02d}-{(i%28)+1:02d}', 'categoria':'Mercado',
                'valor':round((i%10000)/100+0.01,2), 'accountId':'acc1', 'formaPagamento':'Pix'
            })
        payload['dataByProfile']['p1']['transacoes']=tx
        seed=BorionDatabase(db_path)
        t=time.perf_counter(); seed.import_legacy_backup(copy.deepcopy(payload)); seed_seconds=time.perf_counter()-t
        seed.close()

        opens=[]; snapshots=[]; totals=[]
        snapshot_tx_counts=[]
        for _ in range(RUNS):
            t0=time.perf_counter(); db=BorionDatabase(db_path); t1=time.perf_counter()
            snapshot=db.load_account_snapshot(); t2=time.perf_counter()
            opens.append(t1-t0); snapshots.append(t2-t1); totals.append(t2-t0)
            snapshot_tx_counts.append(len(snapshot['dataByProfile']['p1']['transacoes']))
            db.close()
        db=BorionDatabase(db_path)
        t=time.perf_counter(); health=db.health_report(); health_seconds=time.perf_counter()-t
        db.close()
        result={
            'benchmarkVersion':1,
            'transactionCount':COUNT,
            'runs':RUNS,
            'seedImportMs':ms(seed_seconds),
            'coreOpenMs':{'min':ms(min(opens)),'median':ms(statistics.median(opens)),'mean':ms(statistics.mean(opens)),'max':ms(max(opens))},
            'loadAccountSnapshotMs':{'min':ms(min(snapshots)),'median':ms(statistics.median(snapshots)),'mean':ms(statistics.mean(snapshots)),'max':ms(max(snapshots))},
            'openPlusSnapshotMs':{'min':ms(min(totals)),'median':ms(statistics.median(totals)),'mean':ms(statistics.mean(totals)),'max':ms(max(totals))},
            'fullHealthCheckMs':ms(health_seconds),
            'healthOk':bool(health.get('ok')),
            'snapshotTransactionCounts':snapshot_tx_counts,
            'designNote':'Startup performs canonical payload validation and count checks only; derived-index cryptographic fingerprinting remains in health/backup, outside first render.',
        }
        print(json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True))
        return 0 if health.get('ok') and all(x==COUNT for x in snapshot_tx_counts) else 1
if __name__=='__main__': raise SystemExit(main())
