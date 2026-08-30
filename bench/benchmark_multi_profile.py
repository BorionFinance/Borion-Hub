import argparse
import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.borion_core import SCHEMA_SQL


def run(profile_count: int = 50, rows_per_profile: int = 20_000):
    total = profile_count * rows_per_profile
    with tempfile.TemporaryDirectory(prefix="borion_multi_bench_") as td:
        db_path = Path(td) / "bench.sqlite"
        conn = sqlite3.connect(db_path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA_SQL)

        conn.execute("BEGIN")
        for p in range(1, profile_count + 1):
            pid = f"p{p:03d}"
            conn.execute("INSERT INTO profiles(id,name,raw_json) VALUES(?,?,?)", (pid, f"Perfil {p}", "{}"))
            conn.execute(
                "INSERT INTO profile_payloads(profile_id,raw_json,sha256,updated_at) VALUES(?,?,?,0)",
                (pid, "{}", "x"),
            )
        conn.commit()

        start = time.perf_counter()
        conn.execute("BEGIN")
        conn.execute(
            """
            WITH RECURSIVE profiles(p) AS (
              SELECT 1 UNION ALL SELECT p+1 FROM profiles WHERE p < ?
            ), seq(x) AS (
              SELECT 1 UNION ALL SELECT x+1 FROM seq WHERE x < ?
            )
            INSERT INTO transactions(profile_id,id,kind,name,tx_date,category,value_cents,account_id,payment_method,raw_json)
            SELECT printf('p%03d', p),
                   printf('tx-p%03d-%06d', p, x),
                   CASE WHEN x%5=0 THEN 'receita' ELSE 'variavel' END,
                   'Registro '||x,
                   printf('%04d-%02d-%02d', 2000 + ((x/365)%50), 1 + ((x/30)%12), 1 + (x%28)),
                   CASE WHEN x%3=0 THEN 'Mercado' ELSE 'Outro' END,
                   (x + p*17)%100000,
                   'acc'||(x%8),
                   'Pix',
                   '{}'
            FROM profiles CROSS JOIN seq
            """,
            (profile_count, rows_per_profile),
        )
        conn.commit()
        insert_s = time.perf_counter() - start

        # Cold-ish repeated profile switching/query test over every profile.
        switch_times = []
        annual_counts = 0
        for p in range(1, profile_count + 1):
            pid = f"p{p:03d}"
            q0 = time.perf_counter()
            row = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(value_cents),0) FROM transactions "
                "WHERE profile_id=? AND tx_date BETWEEN '2026-01-01' AND '2026-12-31'",
                (pid,),
            ).fetchone()
            switch_times.append((time.perf_counter() - q0) * 1000)
            annual_counts += row[0]

        q0 = time.perf_counter()
        one_profile_decade = conn.execute(
            "SELECT category, COUNT(*), SUM(value_cents) FROM transactions "
            "WHERE profile_id='p025' AND tx_date BETWEEN '2020-01-01' AND '2029-12-31' GROUP BY category"
        ).fetchall()
        one_profile_decade_ms = (time.perf_counter() - q0) * 1000

        q0 = time.perf_counter()
        all_profiles_aggregate = conn.execute(
            "SELECT profile_id, COUNT(*), SUM(value_cents) FROM transactions "
            "WHERE tx_date BETWEEN '2020-01-01' AND '2029-12-31' GROUP BY profile_id"
        ).fetchall()
        all_profiles_aggregate_ms = (time.perf_counter() - q0) * 1000

        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        fk_issues = conn.execute("PRAGMA foreign_key_check").fetchall()
        actual = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.close()
        db_mb = db_path.stat().st_size / (1024 * 1024)

        switch_sorted = sorted(switch_times)
        p95_idx = min(len(switch_sorted) - 1, max(0, int(len(switch_sorted) * 0.95) - 1))
        return {
            "profiles": profile_count,
            "rows_per_profile": rows_per_profile,
            "records_expected": total,
            "records_actual": actual,
            "insert_seconds": round(insert_s, 4),
            "annual_query_avg_ms": round(sum(switch_times) / len(switch_times), 4),
            "annual_query_p95_ms": round(switch_sorted[p95_idx], 4),
            "annual_query_max_ms": round(max(switch_times), 4),
            "annual_rows_across_profiles": annual_counts,
            "one_profile_decade_aggregate_ms": round(one_profile_decade_ms, 4),
            "all_profiles_decade_aggregate_ms": round(all_profiles_aggregate_ms, 4),
            "all_profiles_aggregate_rows": len(all_profiles_aggregate),
            "db_mb": round(db_mb, 2),
            "integrity": integrity,
            "foreign_key_issues": len(fk_issues),
            "ok": actual == total and integrity == "ok" and not fk_issues and len(one_profile_decade) > 0,
        }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--profiles", type=int, default=50)
    ap.add_argument("--rows-per-profile", type=int, default=20_000)
    args = ap.parse_args()
    print(json.dumps(run(args.profiles, args.rows_per_profile), indent=2, ensure_ascii=False))
