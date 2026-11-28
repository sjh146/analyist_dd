#!/usr/bin/env python3
"""CG553 — 라이브에서 0.0 으로 대체되는 챔피언 피처가 '순위'를 바꾸는가(읽기 전용).

WHY: _cg524_live_feature_parity 감사(2026-11-29 02:0x)에서 배포 챔피언 199피처 중
6개 rank_*(rank_return_5d·rank_return_20d·rank_volatility_20d·rank_volume_ratio_5·
rank_volume_ratio_20·rank_ma_position_5)가 **런타임에 산출되지 않아 전 종목 0.0** 으로
들어간다(학습 패널에서는 6개 모두 비영 100%, gain 합 2.57%). 날짜 내 상수면 순위는
불변이고(점수 분포만 이동), 날짜 내 변화가 있으면 순위가 오염된다 — 이 스크립트는
패널에서 그 6개만 0 으로 만든 재채점과 원본 채점의 **날짜별 횡단면 순위 상관**을 잰다.

측정:
  1) 날짜별 Spearman(score_full, score_masked) — 평균/최소/0.95 미만 날짜 수
  2) top-4 집합 일치율(날짜별 Jaccard 평균, 완전일치 날짜 수)
  3) 6개 피처의 날짜 내 표준편차가 0 인 날짜 수(순위 불변 논리의 검증)

사용: docker exec stock_xgboost_ml python /app/scripts/_cg553_rank_zero_impact.py
출력: /app/reports/overnight/cg553_rank_zero_impact.json
"""
from __future__ import annotations

import argparse
import json
import pickle
from collections import defaultdict

import numpy as np

ZEROED = [
    "rank_return_5d",
    "rank_return_20d",
    "rank_volatility_20d",
    "rank_volume_ratio_5",
    "rank_volume_ratio_20",
    "rank_ma_position_5",
]


def spearman(a, b):
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    ok = np.isfinite(a) & np.isfinite(b)
    a, b = a[ok], b[ok]
    if len(a) < 4 or np.all(a == a[0]) or np.all(b == b[0]):
        return None
    ra = np.argsort(np.argsort(a)).astype(float)
    rb = np.argsort(np.argsort(b)).astype(float)
    ra -= ra.mean()
    rb -= rb.mean()
    den = np.sqrt((ra ** 2).sum() * (rb ** 2).sum())
    return float((ra * rb).sum() / den) if den else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", default="/app/app/models/wf/panel_200liq_short.npz")
    ap.add_argument("--model-dir", default="/app/app/models/champion")
    ap.add_argument("--k", type=int, default=4)
    ap.add_argument("--out", default="/app/reports/overnight/cg553_rank_zero_impact.json")
    ap.add_argument("--dump-jsonl", default=None,
                    help="full/masked 점수를 fillable_topk_expectancy 입력으로 덤프(태그 CG553_full/CG553_rank0)")
    args = ap.parse_args()

    p = np.load(args.panel, allow_pickle=True)
    cols = [str(c) for c in p["feature_names"]]
    X = np.asarray(p["X"], dtype=np.float32)
    dates = np.asarray(p["dates"]).astype(str)
    codes = np.asarray(p["codes"]).astype(str)

    names = json.load(open(f"{args.model_dir}/feature_names.json"))
    idx = {c: i for i, c in enumerate(cols)}
    missing = [f for f in names if f not in idx]
    M = np.zeros((X.shape[0], len(names)), dtype=np.float32)
    for j, f in enumerate(names):
        if f in idx:
            M[:, j] = X[:, idx[f]]

    booster = pickle.load(open(f"{args.model_dir}/xgboost_model.pkl", "rb"))["model"]
    import xgboost as xgb

    s_full = booster.predict(xgb.DMatrix(M))

    M2 = M.copy()
    zero_idx = [j for j, f in enumerate(names) if f in ZEROED]
    M2[:, zero_idx] = 0.0
    s_mask = booster.predict(xgb.DMatrix(M2))

    by_date = defaultdict(list)
    for i, d in enumerate(dates):
        by_date[d].append(i)

    rhos, jac, exact, n_const_dates = [], [], 0, 0
    for d, ii in sorted(by_date.items()):
        if len(ii) < 8:
            continue
        ii = np.asarray(ii)
        r = spearman(s_full[ii], s_mask[ii])
        if r is not None:
            rhos.append(r)
        top_a = set(ii[np.argsort(-s_full[ii])[: args.k]])
        top_b = set(ii[np.argsort(-s_mask[ii])[: args.k]])
        inter = len(top_a & top_b)
        jac.append(inter / len(top_a | top_b) if (top_a | top_b) else 0.0)
        if inter == len(top_a):
            exact += 1
        consts = [j for j, f in enumerate(names) if f in ZEROED]
        sd = np.nanstd(M[ii][:, consts], axis=0)
        if float(np.nanmax(sd)) == 0.0:
            n_const_dates += 1

    out = {
        "panel": args.panel,
        "n_rows": int(X.shape[0]),
        "n_dates_scored": int(len(rhos)),
        "champion_n_features": len(names),
        "missing_from_panel": missing,
        "zeroed_features": ZEROED,
        "rank_zeroed": {
            "spearman_mean": round(float(np.mean(rhos)), 6) if rhos else None,
            "spearman_min": round(float(np.min(rhos)), 6) if rhos else None,
            "n_lt_0.95": int(sum(1 for r in rhos if r < 0.95)),
            "topk_jaccard_mean": round(float(np.mean(jac)), 6) if jac else None,
            "dates_full_topk_match": int(exact),
            "dates_zeroed_features_constant": int(n_const_dates),
        },
        "score_stats": {
            "full_mean": float(np.mean(s_full)),
            "full_sd": float(np.std(s_full)),
            "masked_mean": float(np.mean(s_mask)),
            "masked_sd": float(np.std(s_mask)),
        },
    }
    with open(args.out, "w") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)

    if args.dump_jsonl:
        n = 0
        with open(args.dump_jsonl, "w") as fh:
            for tag, sc in (("CG553_full", s_full), ("CG553_rank0", s_mask)):
                for i in range(len(dates)):
                    fh.write(json.dumps({
                        "exp": tag, "date": str(dates[i]), "code": str(codes[i]),
                        "y_pred": round(float(sc[i]), 8),
                    }) + "\n")
                    n += 1
        out["dump_jsonl"] = {"path": args.dump_jsonl, "rows": n}

    print(json.dumps(out, ensure_ascii=False, indent=1))
    print("OUT:", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
