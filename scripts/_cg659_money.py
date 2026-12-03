#!/usr/bin/env python3
"""_cg659_money — 공매도 축 종결용 '돈 지표' (IC 아님).

왜: 스킬 최우선 규칙 5 — 축을 닫을 때도 근거를 돈 지표로 남긴다.
   IC/stride 결과(ic_mean −0.0078, 부호 12/22)만으로 닫으면 'AUC 안 올랐다'와 구분되지 않는다.
   여기서는 같은 패널에서 **체결 가능 필터 + 수수료 왕복 0.21%p** 를 적용한
   상·하위 분위(각 10%) h5 보유 순기대를 풀평균과 비교한다.

체결 필터(근사): 진입일 종가→다음 행 종가 수익률 r1 ≥ +29%(상한가 근사) 는 매수 불가로 제외.
  (krx_total_trading_value 는 2026-09-23 이후 0 위장 적재라 거래대금 필터로 쓸 수 없다 — KRX-01)

사용(컨테이너):
  python -u /app/scripts/_cg659_money.py --panel /app/app/models/wf/panel_prod200_v6o_mh.npz \
      --feature short_selling_ratio --horizon 5 --q 0.10 --out /app/reports/overnight/cg659_money.json
"""
import argparse
import json

import numpy as np
import pandas as pd

FEE = 0.21  # %p 왕복


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", required=True)
    ap.add_argument("--feature", required=True)
    ap.add_argument("--horizon", type=int, default=5)
    ap.add_argument("--q", type=float, default=0.10)
    ap.add_argument("--min-cov", type=float, default=0.5)
    ap.add_argument("--limit-up", type=float, default=0.29)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    z = np.load(a.panel, allow_pickle=True)
    names = [str(x) for x in z["feature_names"]]
    X = np.asarray(z["X"], dtype=np.float64)
    codes = np.asarray([str(c) for c in z["codes"]])
    dates = np.asarray([str(d) for d in z["dates"]])
    price = np.asarray(z["price"], dtype=np.float64)

    if a.feature not in names:
        raise SystemExit(f"피처 없음: {a.feature}")
    col = X[:, names.index(a.feature)]

    # 종목별 시계열: 다음 h행 수익(h5), 다음 1행 수익(r1)
    ser = pd.Series(price)
    g = ser.groupby(codes, sort=False)
    ret_h = g.transform(lambda s: s.shift(-a.horizon) / s - 1.0).values
    ret_1 = g.transform(lambda s: s.shift(-1) / s - 1.0).values

    udates = sorted(set(dates.tolist()))
    rows = []
    for dt in udates:
        sel = dates == dt
        x, rh, r1 = col[sel], ret_h[sel], ret_1[sel]
        cov = np.isfinite(x) & (np.abs(x) > 1e-9)
        if cov.mean() < a.min_cov:
            continue
        ok = np.isfinite(rh) & np.isfinite(r1) & (r1 < a.limit_up) & np.isfinite(x)
        if ok.sum() < 30:
            continue
        xx, rr = x[ok], rh[ok]
        hi = np.quantile(xx, 1 - a.q)
        lo = np.quantile(xx, a.q)
        top = rr[xx >= hi]
        bot = rr[xx <= lo]
        rows.append({"date": dt, "n": int(ok.sum()),
                     "pool": float(np.mean(rr) * 100), "top": float(np.mean(top) * 100),
                     "bottom": float(np.mean(bot) * 100)})

    if not rows:
        raise SystemExit("표본 없음")

    def agg(key):
        v = np.array([r[key] for r in rows], dtype=float)
        return {"mean_pct": round(float(v.mean()), 3),
                "half1": round(float(v[: len(v) // 2].mean()), 3),
                "half2": round(float(v[len(v) // 2:].mean()), 3),
                "t": round(float(v.mean() / (v.std(ddof=1) / np.sqrt(len(v)))), 2)
                if len(v) > 2 and v.std(ddof=1) > 0 else None}

    out = {"panel": a.panel, "feature": a.feature, "horizon": a.horizon, "q": a.q,
           "n_dates": len(rows), "fee_pct": FEE,
           "pool": agg("pool"), "top": agg("top"), "bottom": agg("bottom")}
    for k in ("top", "bottom"):
        d = np.array([r[k] - r["pool"] for r in rows])
        out[k + "_minus_pool"] = {
            "mean_pct": round(float(d.mean()), 3),
            "per_session_pct": round(float(d.mean() / a.horizon), 3),
            "net_of_fee_pct": round(float(d.mean() - FEE), 3),
            "half1": round(float(d[: len(d) // 2].mean()), 3),
            "half2": round(float(d[len(d) // 2:].mean()), 3),
            "t": round(float(d.mean() / (d.std(ddof=1) / np.sqrt(len(d)))), 2)
            if len(d) > 2 and d.std(ddof=1) > 0 else None,
        }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if a.out:
        with open(a.out, "w") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print("저장:", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
