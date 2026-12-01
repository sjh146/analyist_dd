"""진단(CG-신규): 공매도 원천 붕괴가 배포 챔피언 입력을 조용히 죽였는가.

측정 2개(학습 없음, 읽기 전용):
 A) 배포 챔피언 xgboost_model.pkl 의 short_* 피처 중요도 비중
 B) 패널(기본 panel_prod200_v6o.npz)에서 short_* 피처의 날짜별 비영 비율 —
    붕괴 시점(2026-11-18) 전/후 비교

사용:
  docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/cg_diag_shortfill.py \
     --panel app/models/wf/panel_prod200_v6o.npz --out reports/overnight/cg_diag_shortfill.json'
"""
from __future__ import annotations

import argparse
import json
import os
import pickle

import numpy as np

SHORT_KEYS = ("short_interest_ratio", "short_medium_term_momentum", "short_selling_ratio")
CUT = "2026-11-18"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", default="app/models/wf/panel_prod200_v6o.npz")
    ap.add_argument("--champ", default="app/models/champion")
    ap.add_argument("--out", default="reports/overnight/cg_diag_shortfill.json")
    args = ap.parse_args()

    res: dict = {"panel": args.panel, "champ": args.champ, "cut": CUT}

    imp = {}
    names = None
    try:
        with open(os.path.join(args.champ, "feature_names.json")) as fh:
            names = json.load(fh)
    except Exception as exc:  # noqa: BLE001
        res["champ_error"] = f"feature_names: {exc}"
    try:
        with open(os.path.join(args.champ, "xgboost_model.pkl"), "rb") as fh:
            model = pickle.load(fh)
        booster = model.get("model") if isinstance(model, dict) else model
        if hasattr(booster, "get_booster"):
            booster = booster.get_booster()
        score = booster.get_score(importance_type="gain")
        sem = {}
        for k, v in score.items():
            if names and k.startswith("f") and k[1:].isdigit():
                i = int(k[1:])
                sem[names[i] if i < len(names) else k] = v
            else:
                sem[k] = v
        score = sem
        total = float(sum(score.values())) or 1.0
        for k in SHORT_KEYS:
            imp[k] = {
                "gain": round(float(score.get(k, 0.0)), 6),
                "gain_share_pct": round(100.0 * float(score.get(k, 0.0)) / total, 4),
            }
        res["champ_short_importance"] = imp
        res["champ_short_gain_share_sum_pct"] = round(sum(v["gain_share_pct"] for v in imp.values()), 4)
        top = sorted(score.items(), key=lambda kv: kv[1], reverse=True)[:10]
        res["champ_top10_feature_share_pct"] = [
            [k, round(100.0 * v / total, 3)] for k, v in top
        ]
        res["champ_top25"] = [[k, round(100.0 * v / total, 3)] for k, v in
                              sorted(score.items(), key=lambda kv: kv[1], reverse=True)[:25]]
    except Exception as exc:  # noqa: BLE001
        res["champ_error_model"] = str(exc)

    z = np.load(args.panel, allow_pickle=True)
    X = z["X"]
    fnames = [str(x) for x in z["feature_names"]]
    dates = np.array([str(d) for d in z["dates"]])
    cols = {k: fnames.index(k) for k in SHORT_KEYS if k in fnames}
    res["panel_shape"] = list(X.shape)
    res["panel_date_range"] = [str(min(dates)), str(max(dates))]
    res["panel_feature_cols_found"] = cols
    per = {}
    for k, c in cols.items():
        v = X[:, c]
        d = {}
        for dt in np.unique(dates):
            m = dates == dt
            vv = v[m]
            d[dt] = round(float(np.mean(np.abs(vv) > 1e-12)), 4)
        pre = [d[x] for x in d if x < CUT]
        post = [d[x] for x in d if x >= CUT]
        per[k] = {
            "n_dates": len(d),
            "pre_mean_nonzero": round(float(np.mean(pre)), 4) if pre else None,
            "post_mean_nonzero": round(float(np.mean(post)), 4) if post else None,
            "post_last5": {x: d[x] for x in sorted(d)[-5:]},
        }
    res["panel_nonzero_by_feature"] = per

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
