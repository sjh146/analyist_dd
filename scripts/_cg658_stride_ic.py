#!/usr/bin/env python3
"""_cg658_stride_ic — 겹침 라벨(h5)에서 횡단면 IC 의 '유효표본' 을 분리한다.

왜: panel_feature_screen 의 ic_t 는 날짜별 IC 14개를 독립으로 세지만, h5 라벨은 인접일이
4/5 겹친다 → t 가 √5 배 부풀려진다. 19일 창에서 공매도 계열이 pooled AUC 0.57 로 튀어나온 것이
'정보' 인지 '짧은 창 + 겹침' 인지 구분하려면 (a) 날짜별 IC 분포, (b) 비중첩(stride≥h) 부분표본,
(c) 데이터가 있는 날만(비영 커버리지) 계산한 IC 를 함께 봐야 한다.

사용(컨테이너):
  docker exec stock_xgboost_ml python -u /app/scripts/_cg658_stride_ic.py \
      --panel /app/app/models/wf/panel_prod200_d25p200_1203c.npz \
      --features short_selling_ratio,short_ratio_5d,days_to_cover,short_interest_ratio --out ...
"""
import argparse
import json

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", required=True)
    ap.add_argument("--features", required=True)
    ap.add_argument("--horizon", type=int, default=5)
    ap.add_argument("--q", type=float, default=0.30)
    ap.add_argument("--min-cov", type=float, default=0.5,
                    help="날짜내 비영 비율이 이 값 이상인 날만 IC 계산")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    d = np.load(a.panel, allow_pickle=True)
    names = [str(x) for x in d["feature_names"]]
    X = np.asarray(d["X"], dtype=np.float64)
    codes = np.asarray([str(c) for c in d["codes"]])
    dates = np.asarray([str(x) for x in d["dates"]])
    price = np.asarray(d["price"], dtype=np.float64)

    ret = pd.Series(price, index=pd.RangeIndex(len(price))).groupby(codes, sort=False).transform(
        lambda s: s.shift(-a.horizon) / s - 1.0).values
    hi = pd.Series(ret).groupby(dates).transform(lambda s: s.quantile(1 - a.q)).values
    lo = pd.Series(ret).groupby(dates).transform(lambda s: s.quantile(a.q)).values
    y = np.full(len(ret), np.nan)
    y[ret > hi] = 1.0
    y[ret < lo] = 0.0

    udates = sorted(set(dates.tolist()))
    didx = {dt: i for i, dt in enumerate(udates)}
    di = np.array([didx[x] for x in dates])

    res = {"panel": a.panel, "n_rows": int(len(X)), "n_dates": len(udates),
           "date_min": udates[0], "date_max": udates[-1], "features": {}}

    for feat in a.features.split(","):
        feat = feat.strip()
        if feat not in names:
            res["features"][feat] = {"present": False}
            continue
        col = X[:, names.index(feat)]
        m = (y == y) & np.isfinite(col)
        pooled = None
        if m.sum() > 200 and len(set(y[m].astype(int))) > 1:
            pooled = float(roc_auc_score(y[m].astype(int), col[m]))

        per_date = []
        for dt in udates:
            sel = (di == didx[dt]) & m
            n = int(sel.sum())
            if n < 8:
                continue
            xv, rv = col[sel], ret[sel]
            nz = float(np.mean(xv != 0))
            if nz < a.min_cov or np.std(xv) == 0 or np.std(rv) == 0:
                continue
            ic = float(np.corrcoef(xv, rv)[0, 1])
            auc = None
            yy = y[sel]
            if np.isfinite(yy).all() and len(set(yy.astype(int))) > 1:
                auc = float(roc_auc_score(yy.astype(int), xv))
            per_date.append({"date": dt, "n": n, "nonzero": round(nz, 3),
                             "ic": round(ic, 4), "auc": None if auc is None else round(auc, 4)})

        # 비중첩 부분표본: 앞에서부터 h 거래일 이상 떨어진 날만
        stride, last = [], None
        for r in per_date:
            k = didx[r["date"]]
            if last is None or k - last >= a.horizon:
                stride.append(r["ic"])
                last = k
        ics = [r["ic"] for r in per_date]
        rec = {
            "present": True,
            "pooled_auc": None if pooled is None else round(pooled, 4),
            "n_dates_with_data": len(per_date),
            "ic_mean": round(float(np.mean(ics)), 4) if ics else None,
            "ic_std": round(float(np.std(ics, ddof=1)), 4) if len(ics) > 1 else None,
            "ic_positive": int(sum(1 for x in ics if x > 0)),
            "ic_t_naive": (round(float(np.mean(ics) / (np.std(ics, ddof=1) / np.sqrt(len(ics)))), 2)
                           if len(ics) > 2 and np.std(ics, ddof=1) > 0 else None),
            "stride_dates": len(stride),
            "stride_ic_mean": round(float(np.mean(stride)), 4) if stride else None,
            "stride_positive": int(sum(1 for x in stride if x > 0)),
            "per_date": per_date,
        }
        res["features"][feat] = rec

    print(json.dumps({k: v for k, v in res.items() if k != "features"}, ensure_ascii=False))
    for f, r in res["features"].items():
        print(f"{f:24s} present={r.get('present')} pooledAUC={r.get('pooled_auc')} "
              f"days={r.get('n_dates_with_data')} IC={r.get('ic_mean')}±{r.get('ic_std')} "
              f"(+{r.get('ic_positive')}/{r.get('n_dates_with_data')}) t_naive={r.get('ic_t_naive')} "
              f"| stride n={r.get('stride_dates')} IC={r.get('stride_ic_mean')} (+{r.get('stride_positive')})")

    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print("저장:", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
