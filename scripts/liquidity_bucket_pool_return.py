#!/usr/bin/env python3
"""liquidity_bucket_pool_return.py — 유동성 분위별 '체결가능 풀' h5 동일비중 순수익 측정기.

WHY (실측 배경)
  CG673(유니버스 돈 번역)에서 k5 짝Δ +2.874%p 가 나왔지만 필터가 ctl200 행의 80%를 지워
  두 arm 의 거래 모집단이 달라졌고, 같은-풀 널도 liq250 +0.457 vs ctl200 −0.169 로 갈렸다.
  CG674(10폴드 같은-풀)는 그 엣지를 재현하지 못했다(Δ+1.115 t1.34, 상위5종목 제거 시 −1.796).
  즉 남은 질문은 '모델이 아니라 유니버스(유동성 사다리)가 돈을 만드는가'다. 그걸 재는 도구가 없었다.

WHAT
  세션마다 사전 20세션 평균 거래대금(당일 제외 = as-of 안전)으로 체결가능 종목을 5분위로 나누고,
  각 분위의 동일비중 h5 순수익(종가→종가, 수수료 왕복 0.21%p 차감)을 기록한다.
  겹침을 피하려 stride(=horizon) 세션만 사용. 판정은 분위 사다리의 단조성 + 앞/뒤 절반 부호.

  모델 arm 이 아니라 시장 구조(베타) 측정이다 — 승격 근거가 아니라 '왜 풀평균이 갈리는가'의 분해.

주의(한계)
  market_data 는 상장폐지 종목이 없을 수 있어 생존편향이 있다(상방 편향). 분위 '간' 비교에는
  상대적으로 덜 민감하지만 절대 수준은 낙관적일 수 있다 — 보고에 명시할 것.

사용(컨테이너 안)
  docker exec stock_xgboost_ml sh -c 'cd /app && OMP_NUM_THREADS=2 timeout 900 python -u \
    scripts/liquidity_bucket_pool_return.py --start 2025-08-04 --end 2026-11-17 \
    --horizon 5 --stride 5 --json-out /app/reports/overnight/cg675_liq_ladder.json'
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fillable_expectancy import FEE_BUY, FEE_SELL, TAX_SELL  # noqa: E402

ROUND_TRIP_PCT = (FEE_BUY + FEE_SELL + TAX_SELL) * 100.0  # 0.21%p


def db_connect():
    import psycopg2
    return psycopg2.connect(
        host=os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.environ.get("POSTGRES_PORT", "5434")),
        dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
        user=os.environ.get("POSTGRES_USER", "stock_user"),
        password=os.environ.get("POSTGRES_PASSWORD", ""),
    )


def tstat(xs):
    xs = [x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))]
    n = len(xs)
    if n < 3:
        return (float("nan"), n)
    m = float(np.mean(xs))
    sd = float(np.std(xs, ddof=1))
    if sd == 0:
        return (float("nan"), n)
    return (m / (sd / math.sqrt(n)), n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2025-08-04")
    ap.add_argument("--end", default="2026-11-17")
    ap.add_argument("--horizon", type=int, default=5)
    ap.add_argument("--stride", type=int, default=0, help="0 = horizon")
    ap.add_argument("--buckets", type=int, default=5)
    ap.add_argument("--lookback", type=int, default=20)
    ap.add_argument("--min-value", type=float, default=5e9, help="당일 거래대금 하한(원)")
    ap.add_argument("--max-day-chg", type=float, default=25.0, help="당일등락 상한(%)")
    ap.add_argument("--min-price", type=float, default=1000.0)
    ap.add_argument("--json-out", default="")
    a = ap.parse_args()
    h = a.horizon
    stride = a.stride or h

    conn = db_connect()
    # lookback·forward 를 위해 캘린더 여유를 두고 넉넉히 당겨온다.
    pad0 = (pd.Timestamp(a.start) - pd.Timedelta(days=60)).date().isoformat()
    pad1 = (pd.Timestamp(a.end) + pd.Timedelta(days=30)).date().isoformat()
    q = ("SELECT stock_code, trade_date, close_price, trading_value FROM market_data "
         "WHERE trade_date BETWEEN %s AND %s")
    df = pd.read_sql(q, conn, params=[pad0, pad1])
    conn.close()
    df["stock_code"] = df["stock_code"].astype(str).str.zfill(6)
    for c in ("close_price", "trading_value"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.drop_duplicates(["trade_date", "stock_code"], keep="last")

    close = df.pivot(index="trade_date", columns="stock_code", values="close_price").sort_index()
    tval = df.pivot(index="trade_date", columns="stock_code", values="trading_value").sort_index()
    # DB 는 datetime.date 를 준다 — 문자열(ISO)로 정규화해 구간 비교·출력을 단순화한다.
    close.index = [d.isoformat() if hasattr(d, "isoformat") else str(d) for d in close.index]
    tval.index = [d.isoformat() if hasattr(d, "isoformat") else str(d) for d in tval.index]
    close = close.where(close > 0)
    dates = list(close.index)

    in_win = [i for i, d in enumerate(dates) if a.start <= d <= a.end]
    # stride: 창의 끝에서부터 h 간격으로 (겹침 없는 h5 세션)
    picked = [i for i in in_win if (len(dates) - 1 - i) % stride == 0]
    picked = [i for i in picked if i >= a.lookback and i + h <= len(dates) - 1]

    per_session = []
    for i in picked:
        liq = tval.iloc[i - a.lookback:i].mean(axis=0, skipna=True)
        liq_cnt = tval.iloc[i - a.lookback:i].notna().sum(axis=0)
        row_close = close.iloc[i]
        prev_close = close.iloc[i - 1]
        fwd_close = close.iloc[i + h]
        day_chg = (row_close / prev_close - 1.0) * 100.0
        fwd_ret = (fwd_close / row_close - 1.0) * 100.0 - ROUND_TRIP_PCT

        mask = (
            (tval.iloc[i] >= a.min_value)
            & (day_chg < a.max_day_chg)
            & (row_close >= a.min_price)
            & fwd_ret.notna() & liq.notna() & (liq_cnt >= max(10, a.lookback // 2))
        )
        sub = pd.DataFrame({
            "liq": liq[mask], "ret": fwd_ret[mask], "chg": day_chg[mask],
        }).dropna()
        if len(sub) < a.buckets * 10:
            continue
        sub["bucket"] = pd.qcut(sub["liq"].rank(method="first"), a.buckets, labels=False) + 1
        rec = {"date": str(dates[i]), "n": int(len(sub)),
               "pool": float(sub["ret"].mean()),
               "b": {}}
        for b, g in sub.groupby("bucket"):
            rec["b"][int(b)] = {"ret": float(g["ret"].mean()), "n": int(len(g)),
                                "liq_bil": float(g["liq"].median() / 1e8),
                                "chg": float(g["chg"].mean())}
        per_session.append(rec)

    if not per_session:
        print("세션 0 — 표본 부족", file=sys.stderr)
        return 2

    buckets = sorted(per_session[0]["b"].keys())
    half = len(per_session) // 2

    def agg(rows, key):
        xs = [r["b"][key]["ret"] if key else r["pool"] for r in rows if (key is None or key in r["b"])]
        t, n = tstat(xs)
        return {"mean": float(np.mean(xs)) if xs else None, "t": t, "n": n,
                "pos": (sum(1 for x in xs if x > 0) / len(xs) if xs else None)}

    out = {
        "window": [a.start, a.end], "horizon": h, "stride": stride,
        "fee_round_trip_pct": ROUND_TRIP_PCT, "sessions": len(per_session),
        "first": per_session[0]["date"], "last": per_session[-1]["date"],
        "pool": agg(per_session, None),
        "buckets": {}, "half1": {}, "half2": {},
        "liq_bil_median": {}, "chg_mean": {},
    }
    for b in buckets:
        out["buckets"][b] = agg(per_session, b)
        out["buckets"][b]["Δvs_pool"] = (
            out["buckets"][b]["mean"] - out["pool"]["mean"] if out["pool"]["mean"] is not None else None)
        out["half1"][b] = agg(per_session[:half], b)["mean"]
        out["half2"][b] = agg(per_session[half:], b)["mean"]
        vals = [r["b"][b]["liq_bil"] for r in per_session if b in r["b"]]
        chg = [r["b"][b]["chg"] for r in per_session if b in r["b"]]
        out["liq_bil_median"][b] = float(np.median(vals))
        out["chg_mean"][b] = float(np.mean(chg))

    # 사다리 통계: Q_top − Q_bottom 세션별 짝 Δ, 단조성(Spearman)
    top, bot = buckets[-1], buckets[0]
    pair = [r["b"][top]["ret"] - r["b"][bot]["ret"] for r in per_session
            if top in r["b"] and bot in r["b"]]
    t_pair, n_pair = tstat(pair)
    means = [out["buckets"][b]["mean"] for b in buckets]
    ranks = pd.Series(means).rank().values
    spearman = float(np.corrcoef(np.arange(1, len(buckets) + 1), ranks)[0, 1]) if len(buckets) > 2 else None
    out["ladder"] = {"top_minus_bottom_pct": float(np.mean(pair)) if pair else None,
                     "t": t_pair, "n": n_pair,
                     "spearman_bucket_vs_mean": spearman,
                     "half1_top_minus_bottom": (out["half1"][top] - out["half1"][bot]),
                     "half2_top_minus_bottom": (out["half2"][top] - out["half2"][bot]),
                     "monotone": bool(spearman is not None and abs(spearman) >= 0.8)}
    out["survivorship_warning"] = "market_data 는 상장폐지 종목 결측 가능 — 절대 수준은 낙관 편향"

    print(f"=== 유동성 분위 사다리 · {a.start}~{a.end} · h{h} stride{stride} · 세션 {len(per_session)} "
          f"· 수수료 {ROUND_TRIP_PCT:.2f}%p ===")
    print(f"  풀평균 {out['pool']['mean']:+.3f}%p/세션 (t {out['pool']['t']:.2f} · 양세션 {out['pool']['pos']:.0%})")
    for b in buckets:
        s = out["buckets"][b]
        print(f"  Q{b} liq중앙 {out['liq_bil_median'][b]:7.0f}억 · 수익 {s['mean']:+.3f}%p "
              f"(t {s['t']:.2f} · 양세션 {s['pos']:.0%} · Δ풀 {s['Δvs_pool']:+.3f}) "
              f"| 앞 {out['half1'][b]:+.3f} 뒤 {out['half2'][b]:+.3f}")
    L = out["ladder"]
    print(f"  사다리 Q{top}−Q{bot} {L['top_minus_bottom_pct']:+.3f}%p (짝 t {L['t']:.2f}) · "
          f"Spearman {L['spearman_bucket_vs_mean']:+.2f} · 단조 {L['monotone']} · "
          f"앞 {L['half1_top_minus_bottom']:+.3f} 뒤 {L['half2_top_minus_bottom']:+.3f}")
    print(f"  ⚠ {out['survivorship_warning']}")

    if a.json_out:
        os.makedirs(os.path.dirname(a.json_out), exist_ok=True) if os.path.dirname(a.json_out) else None
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f"[ok] {a.json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
