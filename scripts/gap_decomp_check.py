"""예측 알파의 귀속 분해: 모델 점수가 '익일 시가 갭'에 있는가 '익일 시가 이후 보유'에 있는가.

배포 경로는 익일 시가 진입이다. 라벨은 종가→종가(h5)다. 둘이 어긋나면 AUC 는 돈이 되지 않는다.
읽기 전용 진단(학습 없음) — CG602 실행의 dump-preds 를 재사용한다.
"""
import json
import sys

import numpy as np
import pandas as pd

PANEL = "/app/app/models/wf/panel_prod200_v6o_mho.npz"
PREDS = "/app/reports/overnight/cg602_preds.jsonl"
ARM = "LS_quant_q30_h5"


def main() -> int:
    z = np.load(PANEL, allow_pickle=True)
    px = pd.DataFrame({"code": z["codes"].astype(str), "date": z["dates"].astype(str),
                       "price": z["price"], "open": z["open"]}).sort_values(["code", "date"]).reset_index(drop=True)
    g = px.groupby("code", sort=False)
    px["close_t"] = px["price"]
    px["open_next"] = g["open"].shift(-1)
    px["open_t5"] = g["open"].shift(-6)
    px["gap1"] = px["open_next"] / px["close_t"] - 1.0
    px["h5_oo"] = px["open_t5"] / px["open_next"] - 1.0

    rows = [json.loads(l) for l in open(PREDS)]
    p = pd.DataFrame(rows)
    p = p[p["exp"] == ARM]
    m = p.merge(px[["code", "date", "gap1", "h5_oo"]], on=["code", "date"], how="left")
    m = m.dropna(subset=["gap1", "h5_oo", "y_pred", "fwd_ret"])
    m["rk"] = m.groupby("date")["y_pred"].rank(pct=True, ascending=False)
    print("rows", len(m), "dates", m["date"].nunique())

    for name, sub in (("all", m), ("top30%", m[m.rk <= 0.30]), ("top10%", m[m.rk <= 0.10]),
                      ("bottom30%", m[m.rk > 0.70])):
        print("%-9s n=%6d gap1=%+.3f%% h5_oo=%+.3f%% cc_h5=%+.3f%%" % (
            name, len(sub), sub.gap1.mean() * 100, sub.h5_oo.mean() * 100, sub.fwd_ret.mean() * 100))

    def perdate(x):
        top = x[x.rk <= 0.30]
        return pd.Series({"gap_top": top.gap1.mean(), "gap_all": x.gap1.mean(),
                          "oo_top": top.h5_oo.mean(), "oo_all": x.h5_oo.mean(),
                          "cc_top": top.fwd_ret.mean(), "cc_all": x.fwd_ret.mean()})

    d = m.groupby("date").apply(perdate, include_groups=False).dropna()
    n = len(d)
    for c, label in (("gap", "익일시가 갭"), ("oo", "익일시가→+5일"), ("cc", "종가→종가 h5")):
        dd = (d[c + "_top"] - d[c + "_all"]) * 100
        t = dd.mean() / (dd.std() / np.sqrt(n))
        h1, h2 = dd.iloc[:n // 2].mean(), dd.iloc[n // 2:].mean()
        print("짝Δ %-14s mean %+.3f%%p  t %+.2f  n=%d  halves %+.3f/%+.3f  t값 기준 2 초과=%s" % (
            label, dd.mean(), t, n, h1, h2, abs(t) >= 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
