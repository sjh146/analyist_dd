"""CG639b — 거시/시장레벨 피처가 'as-of' 인지 '최신값' 인지 확인(2 날짜 · 1 종목).

라이브 경로가 최신 거시값을 쓰면 과거 날짜를 재계산할 때 값이 달라져 라이브 점수를 재현할 수 없다
(CG637 의 ρ≈0 원인 후보). 같은 종목의 두 날짜 벡터에서 거시 피처가 **비트 동일**이면 최신값 사용이다.
읽기 전용.
"""
import json
import sys

KEYS = [
    "fx_usd_krw", "fx_change_1m", "ppi_yoy", "cpi_yoy", "yield_spread", "credit_spread",
    "basis", "basis_change_5d", "futures_premium", "program_trading_ratio",
    "economic_event_count_7d", "economic_event_impact",
]


def main() -> int:
    import logging
    logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)
    from app.config import Config
    from app.feature_engine.feature_pipeline import FeaturePipeline
    from app.storage.postgres_storage import PostgresStorage

    Config()
    pg = PostgresStorage()
    conn = pg._get_conn()
    cur = conn.cursor()
    cur.execute("select stock_code from ml_predictions where prediction_date='2026-11-17' order by md5(stock_code) limit 1")
    code = cur.fetchone()[0]
    cur.close()
    pipe = FeaturePipeline(pg_conn=conn)

    out = {"stock_code": code, "dates": {}}
    for dt in ("2026-11-17", "2026-11-26", "2026-12-01"):
        f = pipe.build_features(code, dt)
        out["dates"][dt] = {k: float(f.get(k, 0.0)) for k in KEYS}
    same = [k for k in KEYS if len({out["dates"][d][k] for d in out["dates"]}) == 1]
    out["identical_across_dates"] = same
    out["n_identical"] = len(same)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
