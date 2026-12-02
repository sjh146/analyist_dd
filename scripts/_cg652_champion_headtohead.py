"""CG652 — 11-27 교체 챔피언(199피처) vs 이전 챔피언(Sep-24) 헤드투헤드.

배경(CG651 실측 2026-12-03):
  · 서빙 model_version 이 12-01 부터 champ-20261002T024420 → champ-20261127T133054 로 바뀌었고
    같은 날 확률 분포가 mean 0.2231→0.1001 · max 0.7240→0.3748 로 붕괴했다(모델 교체 효과).
  · 그런데 그 교체(11-27 22:30)에는 OOS 증거가 없었다(CG595). 교체 전 모델은
    app/models/champion_prev_20261127-133054 (962KB · Sep-24 학습), 교체 후는 champion/ (174KB · Oct-01).
  · 이 스크립트는 **같은 종목·같은 날짜의 같은 피처벡터**를 두 모델에 넣어 점수를 만들고,
    돈 지표는 fillable_topk_expectancy.py 로 잰다(수수료·체결성 단일 진실원 재사용).

출력: --out-jsonl (fillable_topk_expectancy 입력 스키마) + --out (요약 JSON)
읽기 전용 — DB 쓰기·모델 변경 없음.
"""
import argparse
import json
import os
import sys


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date-from", required=True)
    ap.add_argument("--date-to", required=True)
    ap.add_argument("--n-stocks", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--max-dates", type=int, default=0, help="0 = 전부")
    ap.add_argument("--new-model", default="/app/app/models/champion")
    ap.add_argument("--old-model", default="/app/app/models/champion_prev_20261127-133054")
    ap.add_argument("--new-tag", default="CG652_new")
    ap.add_argument("--old-tag", default="CG652_old")
    ap.add_argument("--out-jsonl", default="/app/reports/overnight/cg652_headtohead.jsonl")
    ap.add_argument("--out", default="/app/reports/overnight/cg652_headtohead.json")
    a = ap.parse_args()

    import statistics as st

    import numpy as np

    from app.feature_engine.feature_pipeline import FeaturePipeline
    from app.models.xgboost_model import XGBoostModel
    from app.storage.postgres_storage import PostgresStorage

    pg = PostgresStorage()
    conn = pg._get_conn()
    cur = conn.cursor()

    cur.execute(
        "select distinct prediction_date from ml_predictions "
        "where prediction_date between %s and %s order by 1",
        (a.date_from, a.date_to),
    )
    dates = [str(r[0]) for r in cur.fetchall()]
    # 주말·휴장 prediction_date 행(CG379)이 섞여 있으므로 market_data 거래일과 교집합한다.
    cur.execute(
        "select distinct trade_date from market_data "
        "where trade_date between %s and %s",
        (a.date_from, a.date_to),
    )
    trading = {str(r[0]) for r in cur.fetchall()}
    dates = [d for d in dates if d in trading]
    if a.max_dates:
        dates = dates[-a.max_dates:]
    if not dates:
        raise SystemExit("거래일 없음(ml_predictions 범위 확인)")

    def load_model(d):
        names = json.load(open(os.path.join(d, "feature_names.json")))
        m = XGBoostModel()
        m.load(os.path.join(d, "xgboost_model.pkl"))
        return m, names

    m_new, fn_new = load_model(a.new_model)
    m_old, fn_old = load_model(a.old_model)
    pipeline = FeaturePipeline(pg_conn=conn)

    rows = []
    per_date = {}
    for dt in dates:
        cur.execute(
            "select stock_code from ml_predictions where prediction_date = %s "
            "order by md5(stock_code || %s::text) limit %s",
            (dt, str(a.seed), a.n_stocks),
        )
        codes = [r[0] for r in cur.fetchall()]
        pn, po = {}, {}
        for code in codes:
            try:
                feats = pipeline.build_features(code, dt)
            except Exception as e:  # noqa: BLE001
                print(f"  build failed {dt} {code}: {e}", file=sys.stderr)
                continue
            def vec(names):
                v = np.array([feats.get(f, 0.0) for f in names], dtype=np.float32)
                return np.nan_to_num(v, nan=0.0, posinf=0.0, neginf=0.0)
            pn[code] = float(m_new.predict(vec(fn_new).reshape(1, -1))[0])
            po[code] = float(m_old.predict(vec(fn_old).reshape(1, -1))[0])
        if not pn:
            continue
        for tag, d in ((a.new_tag, pn), (a.old_tag, po)):
            for code, score in d.items():
                rows.append({"exp": tag, "fold": 0, "date": dt, "code": code,
                             "y_true": None, "y_pred": score, "fwd_ret": None})
        per_date[dt] = {
            "n": len(pn),
            "new": {"mean": round(st.mean(pn.values()), 4), "max": round(max(pn.values()), 4)},
            "old": {"mean": round(st.mean(po.values()), 4), "max": round(max(po.values()), 4)},
        }
        print(f"{dt}: n={len(pn)} new mean={per_date[dt]['new']['mean']:.4f} "
              f"old mean={per_date[dt]['old']['mean']:.4f}", flush=True)

    os.makedirs(os.path.dirname(a.out_jsonl), exist_ok=True)
    with open(a.out_jsonl, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    summary = {
        "metric": "champion_headtohead",
        "date_from": a.date_from, "date_to": a.date_to,
        "dates": per_date, "n_rows": len(rows),
        "new_model": a.new_model, "old_model": a.old_model,
        "new_features": len(fn_new), "old_features": len(fn_old),
        "out_jsonl": a.out_jsonl,
    }
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print(f"out: {a.out} rows={len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
