import argparse
import sqlite3
import tempfile
import time
import sys
from pathlib import Path

# Allow direct execution from the prototype root or from this bench directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.borion_core import SCHEMA_SQL


def run(n: int):
    with tempfile.TemporaryDirectory(prefix="borion_bench_") as td:
        p = Path(td) / "bench.sqlite"
        c = sqlite3.connect(p)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.executescript(SCHEMA_SQL)
        c.execute("INSERT INTO profiles(id,name,raw_json) VALUES('p1','Bench','{}')")
        c.execute("INSERT INTO profile_payloads(profile_id,raw_json,sha256,updated_at) VALUES('p1','{}','x',0)")
        c.commit()
        start = time.perf_counter()
        # Generate rows inside SQLite to avoid measuring Python/JS object construction.
        c.execute("BEGIN")
        c.execute("""
        WITH RECURSIVE seq(x) AS (
          SELECT 1 UNION ALL SELECT x+1 FROM seq WHERE x < ?
        )
        INSERT INTO transactions(profile_id,id,kind,name,tx_date,category,value_cents,account_id,payment_method,raw_json)
        SELECT 'p1', 'tx'||x,
               CASE WHEN x%5=0 THEN 'receita' ELSE 'variavel' END,
               'Registro '||x,
               printf('%04d-%02d-%02d', 2000 + ((x/365)%50), 1 + ((x/30)%12), 1 + (x%28)),
               CASE WHEN x%3=0 THEN 'Mercado' ELSE 'Outro' END,
               x%100000,
               'acc'||(x%8),
               'Pix',
               '{}'
        FROM seq
        """, (n,))
        c.commit()
        insert_s = time.perf_counter() - start
        start = time.perf_counter()
        row = c.execute("SELECT COUNT(*), COALESCE(SUM(value_cents),0) FROM transactions WHERE profile_id='p1' AND tx_date BETWEEN '2026-01-01' AND '2026-12-31'").fetchone()
        query_ms = (time.perf_counter() - start) * 1000
        start = time.perf_counter()
        row2 = c.execute("SELECT category, COUNT(*), SUM(value_cents) FROM transactions WHERE profile_id='p1' AND tx_date BETWEEN '2020-01-01' AND '2029-12-31' GROUP BY category").fetchall()
        aggregate_ms = (time.perf_counter() - start) * 1000
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        c.close()
        size_mb = p.stat().st_size / (1024*1024)
        return {"records":n,"insert_seconds":round(insert_s,4),"annual_query_ms":round(query_ms,4),"decade_aggregate_ms":round(aggregate_ms,4),"annual_rows":row[0],"db_mb":round(size_mb,2),"integrity":integrity}

if __name__ == '__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('n',type=int,nargs='?',default=1000000); a=ap.parse_args()
    print(run(a.n))
