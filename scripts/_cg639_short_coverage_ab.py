"""(CG639) 공매도 수집 붕괴(11-18, 2,601→203 종목)가 신호 급감(11-17 466 → 11-18 187)의 원인인가.

왜 다시 재는가
  CG634 는 2026-11-27 에 short_* 를 0 으로 만든 A/B 로 "효과 없음(Δ −0.0003)" 판정을 냈다.
  그런데 11-18 부터 short_* 원천은 **이미 92% 종목에서 0** 이다 → 그 날 zeroing 은
  '이미 0 인 것'을 0 으로 만든 것이라 검정력이 없다(공허한 대조).
  올바른 대조는 **붕괴 이전 날짜(11-17)** 에서 같은 입력으로 short_* 만 0 으로 만드는 것이다.

재는 것(한 번의 피처 빌드로 base/zeroed 두 번 채점 → 계산경로 차이 제거):
  ① 날짜별 short_* 그룹 zero_frac (실측 커버리지)
  ② base 점수 분포 vs short_* zeroed 점수 분포 (p50/p90/max/mean, ≥0.55·≥0.6 행수)
  ③ 같은 종목 순위상관(base vs zeroed)
판정:
  11-17 에서 Δn(≥0.6) 이 신호 급감(466→187, −60%)의 절반 이상을 설명하고
  11-26(이미 붕괴)에서 Δ 가 0 에 가까우면 → 붕괴가 신호가뭄의 원인(수집 백필 최우선).
  11-17 에서도 Δ 가 작으면 → 원인 아님, 축을 닫고 다른 원천으로 이동.

읽기 전용 — DB 쓰기·모델 변경 없음.
"""
import argparse
import json
import os
import re
import statistics as st
import sys

OUT_DEFAULT = "/app/reports/cg639_short_coverage_ab.json"
SHORT_PAT = re.compile(r"^short_")


def sample_codes(cur, date: str, n: int, seed: int) -> list:
    cur.execute(
        "select stock_code from ml_predictions where prediction_date = date %s "
        "order by md5(stock_code || %s::text) limit %s",
        (date, str(seed), n),
    )
    return [r[0] for r in cur.fetchall()]


def pearson(a, b):
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    va = sum((v - ma) ** 2 for v in a) ** 0.5
    vb = sum((v - mb) ** 2 for v in b) ** 0.5
    return round(cov / (va * vb), 4) if va * vb else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="2026-11-17", help="붕괴 이전 기준일")
    ap.add_argument("--compare-date", default="2026-11-26", help="붕괴 이후 날짜(공허 대조 확인)")
    ap.add_argument("--n-stocks", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--models-dir", default="/app/app/models")
    ap.add_argument("--out", default=OUT_DEFAULT)
    a = ap.parse_args()

    import logging
    logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)
    import numpy as np
    from app.config import Config
    from app.feature_engine.feature_pipeline import FeaturePipeline
    from app.models.xgboost_model import XGBoostModel
    from app.storage.postgres_storage import PostgresStorage

    cfg = Config()  # noqa: F841 — 서빙과 같은 환경변수
    pg = PostgresStorage()
    conn = pg._get_conn()
    cur = conn.cursor()
    codes = sample_codes(cur, a.date, a.n_stocks, a.seed)
    cur.close()

    champ = os.path.join(a.models_dir, "champion")
    feature_names = json.load(open(os.path.join(champ, "feature_names.json")))
    model = XGBoostModel()
    model.load(os.path.join(champ, "xgboost_model.pkl"))
    idx_short = [i for i, f in enumerate(feature_names) if SHORT_PAT.search(f)]
    # 부스터 gain(모델이 실제로 쓰는 피처와 비중) — 날짜내 상수 피처 비중 계산용
    try:
        gain = model.model.get_score(importance_type="gain")
    except Exception as e:  # noqa: BLE001
        gain = {}
        print(f"gain 조회 실패: {e}", file=sys.stderr)
    gain_by_name = {}
    for k, v in gain.items():
        try:
            gain_by_name[feature_names[int(k[1:])]] = float(v)
        except (ValueError, IndexError):
            gain_by_name[k] = float(v)
    gain_total = sum(gain_by_name.values()) or 1.0
    pipeline = FeaturePipeline(pg_conn=conn)

    out = {
        "metric": "short_coverage_ab",
        "date": a.date,
        "compare_date": a.compare_date,
        "n_stocks_requested": len(codes),
        "n_features": len(feature_names),
        "short_features": [feature_names[i] for i in idx_short],
        "model_gain_top10": [
            [n, round(v / gain_total, 4)]
            for n, v in sorted(gain_by_name.items(), key=lambda kv: -kv[1])[:10]
        ],
        "dates": {},
    }

    for dt in (a.date, a.compare_date):
        base, zeroed, nz_short, nvec, mat = [], [], 0, 0, []
        for code in codes:
            try:
                feats = pipeline.build_features(code, dt)
            except Exception as e:  # noqa: BLE001
                print(f"  build failed {code}: {e}", file=sys.stderr)
                continue
            vec = np.array([feats.get(f, 0.0) for f in feature_names], dtype=np.float32)
            vec = np.nan_to_num(vec, nan=0.0, posinf=0.0, neginf=0.0)
            if idx_short:
                nz_short += sum(1 for i in idx_short if abs(float(vec[i])) > 1e-12)
            z = vec.copy()
            if idx_short:
                z[idx_short] = 0.0
            base.append(float(model.predict_single(vec)["confidence"]))
            zeroed.append(float(model.predict_single(z)["confidence"]))
            mat.append(vec)
            nvec += 1
        if not nvec:
            out["dates"][dt] = {"n": 0}
            continue
        row = {
            "n": nvec,
            "short_zero_frac": round(1.0 - nz_short / float(nvec * max(1, len(idx_short))), 4),
            "base": {
                "p50": round(float(np.percentile(base, 50)), 4),
                "p90": round(float(np.percentile(base, 90)), 4),
                "max": round(float(max(base)), 4),
                "mean": round(float(np.mean(base)), 4),
                "n_ge_055": int(sum(1 for s in base if s >= 0.55)),
                "n_ge_060": int(sum(1 for s in base if s >= 0.60)),
            },
            "short_zeroed": {
                "p50": round(float(np.percentile(zeroed, 50)), 4),
                "p90": round(float(np.percentile(zeroed, 90)), 4),
                "max": round(float(max(zeroed)), 4),
                "mean": round(float(np.mean(zeroed)), 4),
                "n_ge_055": int(sum(1 for s in zeroed if s >= 0.55)),
                "n_ge_060": int(sum(1 for s in zeroed if s >= 0.60)),
            },
            "rank_corr_base_vs_zeroed": pearson(base, zeroed),
        }
        row["delta"] = {
            "mean": round(row["short_zeroed"]["mean"] - row["base"]["mean"], 4),
            "n_ge_060": row["short_zeroed"]["n_ge_060"] - row["base"]["n_ge_060"],
            "max": round(row["short_zeroed"]["max"] - row["base"]["max"], 4),
        }
        # 날짜내 상수 피처 = 횡단면 순위에 기여할 수 없는(날짜 오프셋만 만드는) 피처.
        # 그 피처들이 gain 을 얼마나 차지하는지가 '고정 절대문턱'이 왜 취약한지를 수치로 말해준다.
        const_idx = [i for i in range(len(feature_names))
                     if len({round(float(m[i]), 9) for m in mat}) <= 1]
        const_gain = sum(gain_by_name.get(feature_names[i], 0.0) for i in const_idx)
        row["within_date_constant"] = {
            "n_features": len(const_idx),
            "n_used_by_model": len([i for i in const_idx if feature_names[i] in gain_by_name]),
            "gain_share": round(const_gain / gain_total, 4),
            "top_by_gain": [
                [feature_names[i], round(gain_by_name.get(feature_names[i], 0.0) / gain_total, 4)]
                for i in sorted(const_idx, key=lambda i: -gain_by_name.get(feature_names[i], 0.0))[:10]
                if feature_names[i] in gain_by_name
            ],
        }
        out["dates"][dt] = row
        print(
            f"{dt}: n={nvec} short_zero={row['short_zero_frac']:.3f} "
            f"base p50={row['base']['p50']:.4f} mean={row['base']['mean']:.4f} ge06={row['base']['n_ge_060']} | "
            f"zeroed mean={row['short_zeroed']['mean']:.4f} ge06={row['short_zeroed']['n_ge_060']} | "
            f"Δmean={row['delta']['mean']:+.4f} Δge06={row['delta']['n_ge_060']:+d} ρ={row['rank_corr_base_vs_zeroed']} | "
            f"const_feats={row['within_date_constant']['n_features']} "
            f"const_gain={row['within_date_constant']['gain_share']:.3f}"
        )

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"written: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
