"""CG632 — 라이브 서빙 입력 결손 측정: 2026-12-01 예측 스냅샷 압축(max 0.3748)의 입력측 원인.

배경(실측 2026-12-02 05:1x KST, 읽기 전용 DB):
  · ml_predictions 12-01: 3,170행 · 평균 0.1001 · 최대 0.3748 · conf≥0.55 **0행**
    (11-30: 평균 0.2231 · 최대 0.7240 · ≥0.55 117행)
  · champion 모델 바이너리는 10-01 이후 **불변**(xgboost/lightgbm/catboost pkl mtime 10-01 12:26)
    → 압축은 모델 교체로 설명되지 않는다(robust_auc.json 만 11-27 갱신 = 라벨만 바뀜).
  · 같은 날 원천 결손: minute_close_bars(12-01) 0행 · krx_short_selling(12-01) 0행 ·
    event_features 최신 11-30 · news_mention_features 최신 11-26.

이 스크립트가 재는 것(같은 종목 · 같은 코드경로 · 두 날짜):
  ① 서빙과 동일한 FeaturePipeline.build_features 로 만든 벡터의 **비영(non-zero) 비율**
  ② 그 벡터로 champion 을 채점한 점수 분포(p50/p90/max, ≥0.55 행수)
  ③ 날짜별로 전 종목 0 인 피처 목록 차집합(= 12-01 에서 새로 죽은 입력)
판정: ②의 12-01 분포가 DB 스냅샷(max≈0.375·≥0.55 0)과 일치하면 압축이 **재현**된 것이고,
      ③에 short_*/event_* 가 들어 있으면 원인이 그 입력 결손이다.

읽기 전용 — DB 쓰기·모델 변경 없음.
"""
import argparse
import json
import os
import re
import statistics as st
import sys

OUT_DEFAULT = "/home/jhshi/analyist_dd/data/reports/cg632_live_input_gap.json"
GROUPS = {
    "short": r"^short_",
    "event": r"event|calendar",
    "news": r"^news_|^mention",
    "sns": r"^sns_|^authenticity|^avg_similarity|^sentiment",
    "kalman": r"^kalman_",
    "macro": r"^macro_|cpi|yield|fx_|oil_|ppi_",
}


def sample_codes(cur, date: str, n: int, seed: int) -> list:
    cur.execute(
        "select stock_code from ml_predictions where prediction_date = date %s "
        "order by md5(stock_code || %s::text) limit %s",
        (date, str(seed), n),
    )
    return [r[0] for r in cur.fetchall()]


def build_once(pipeline, codes, date, feature_names):
    import numpy as np

    vectors, zeros = {}, {f: 0 for f in feature_names}
    for code in codes:
        try:
            feats = pipeline.build_features(code, date)
        except Exception as e:  # noqa: BLE001 — 한 종목 실패가 전체를 막지 않는다
            print(f"  build failed {code}: {e}", file=sys.stderr)
            continue
        vec = np.array([feats.get(f, 0.0) for f in feature_names], dtype=np.float32)
        vec = np.nan_to_num(vec, nan=0.0, posinf=0.0, neginf=0.0)
        vectors[code] = vec
        for i, f in enumerate(feature_names):
            if abs(float(vec[i])) < 1e-12:
                zeros[f] += 1
    return vectors, zeros


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="2026-12-01")
    ap.add_argument("--baseline-date", default="2026-11-30")
    ap.add_argument("--n-stocks", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--models-dir", default="/app/app/models")
    ap.add_argument("--out", default=OUT_DEFAULT)
    ap.add_argument("--zero-group", default=None,
                    help="이 그룹(short/event/news/sns/kalman/macro)에 속한 피처를 0 으로 만든 뒤 채점한다(입력결손 A/B)")
    ap.add_argument("--only-date", default=None, help="이 날짜만 측정(빠른 A/B)")
    ap.add_argument("--dump-scores", default=None,
                    help="종목별 재계산 점수를 JSON 으로 저장(라이브 발행 점수와 순위 비교용)")
    a = ap.parse_args()

    import logging
    logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)
    import numpy as np
    from app.config import Config
    from app.feature_engine.feature_pipeline import FeaturePipeline
    from app.models.xgboost_model import XGBoostModel
    from app.storage.postgres_storage import PostgresStorage

    cfg = Config()  # noqa: F841 — 서빙과 같은 환경변수 소비(부작용 없음)
    pg = PostgresStorage()  # 서빙과 동일: main.py 도 _get_conn() 을 파이프라인에 넘긴다
    conn = pg._get_conn()
    cur = conn.cursor()
    codes = sample_codes(cur, a.date, a.n_stocks, a.seed)
    cur.close()

    champ = os.path.join(a.models_dir, "champion")
    feature_names = json.load(open(os.path.join(champ, "feature_names.json")))
    model = XGBoostModel()
    model.load(os.path.join(champ, "xgboost_model.pkl"))

    pipeline = FeaturePipeline(pg_conn=conn)
    out = {
        "metric": "live_input_gap",
        "date": a.date,
        "baseline_date": a.baseline_date,
        "n_stocks_requested": len(codes),
        "n_features": len(feature_names),
        "dates": {},
        "models_dir": champ,
    }
    vecs = {}
    _dates = (a.only_date,) if a.only_date else (a.date, a.baseline_date)
    for dt in _dates:
        vectors, zeros = build_once(pipeline, codes, dt, feature_names)
        if not vectors:
            print(f"{dt}: 벡터 0개 — 측정 불가")
            out["dates"][dt] = {"n": 0}
            continue
        zero_pat = GROUPS.get(a.zero_group) if a.zero_group else None
        zeroed = [f for f in feature_names if zero_pat and re.search(zero_pat, f)]
        scores = []
        score_by_code = {}
        for code, vec in vectors.items():
            v = vec.copy()
            if zeroed:
                idx = [i for i, f in enumerate(feature_names) if f in set(zeroed)]
                v[idx] = 0.0
            sc = model.predict_single(v)["confidence"]
            scores.append(float(sc))
            score_by_code[code] = float(sc)
        nonzero_frac = 1.0 - (sum(zeros.values()) / float(len(vectors) * len(feature_names)))
        grp = {}
        for g, pat in GROUPS.items():
            idx = [f for f in feature_names if re.search(pat, f)]
            if not idx:
                continue
            z = sum(zeros[f] for f in idx) / float(len(idx) * len(vectors))
            grp[g] = {"n": len(idx), "zero_frac": round(z, 4)}
        all_zero = sorted([f for f, z in zeros.items() if z == len(vectors)])
        out["dates"][dt] = {
            "n": len(vectors),
            "nonzero_frac": round(nonzero_frac, 4),
            "groups": grp,
            "scores": {
                "p50": round(float(np.percentile(scores, 50)), 4),
                "p90": round(float(np.percentile(scores, 90)), 4),
                "max": round(float(max(scores)), 4),
                "mean": round(float(np.mean(scores)), 4),
                "n_ge_055": int(sum(1 for s in scores if s >= 0.55)),
            },
            "zeroed_group": a.zero_group,
            "n_zeroed_features": len(zeroed),
            "n_all_zero_features": len(all_zero),
            "all_zero_features": all_zero,
        }
        vecs[dt] = vectors
        out["dates"][dt]["score_by_code"] = score_by_code if a.dump_scores else {}
        print(f"{dt}: n={len(vectors)} nonzero={nonzero_frac:.3f} scores p50={np.percentile(scores,50):.4f} "
              f"p90={np.percentile(scores,90):.4f} max={max(scores):.4f} ge055={sum(1 for s in scores if s>=0.55)}")

    if a.date in out["dates"] and a.baseline_date in out["dates"]:
        new_dead = sorted(set(out["dates"][a.date]["all_zero_features"]) -
                          set(out["dates"][a.baseline_date]["all_zero_features"]))
        revived = sorted(set(out["dates"][a.baseline_date]["all_zero_features"]) -
                         set(out["dates"][a.date]["all_zero_features"]))
        out["newly_dead_on_date"] = new_dead
        out["newly_dead_groups"] = {
            g: [f for f in new_dead if re.search(pat, f)] for g, pat in GROUPS.items()
        }
        out["revived_on_baseline"] = revived[:40]
        sa = out["dates"][a.date]["scores"]
        sb = out["dates"][a.baseline_date]["scores"]
        out["delta"] = {
            "max_ratio": round(sa["max"] / sb["max"], 4) if sb["max"] else None,
            "p90_ratio": round(sa["p90"] / sb["p90"], 4) if sb["p90"] else None,
            "mean_delta": round(sa["mean"] - sb["mean"], 4),
        }
        print(f"신규 전멸 피처 {len(new_dead)}개: {new_dead[:15]}")
        print(f"그룹별: { {g: len(v) for g, v in out['newly_dead_groups'].items()} }")

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("out:", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
