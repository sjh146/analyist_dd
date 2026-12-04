#!/usr/bin/env python3
"""regime_split_edge.py — 모델 top-k 엣지를 시장 레짐별로 분해한다 (CG676).

WHY
  CG675 실측(63세션): 체결가능 풀평균이 앞절반 +1.2% → 뒤절반 −1.4% 로 뒤집혔다. 즉 단일 창에서
  잰 Δ(top-k − 풀)는 **레짐이 섞인 평균**이라, 상승장의 엣지와 하락장의 손실이 서로를 가릴 수 있다.
  모델 AUC 가 안 움직이는 상황(25사이클 연속 미달)에서 남은 저비용 질문은 '언제 매매하지 말아야
  하는가'다 — 그것도 돈 지표로 재야 한다.

WHAT
  덤프 jsonl(all-codes preds) → fillable_topk_expectancy 의 load_rows/enrich/apply_filters/baskets 재사용
  → 세션마다 ①top-k 바스켓 net ②같은 세션 체결가능 풀평균 net ③레짐(풀 20세션 동일가중 누적수익,
  진입일 종가까지 = lookahead 없음)을 계산하고 레짐 부호로 나눠 Δ·t·앞/뒤 절반을 보고한다.

사용(컨테이너 안)
  docker exec stock_xgboost_ml sh -c 'cd /app && OMP_NUM_THREADS=2 timeout 900 python -u \
    scripts/regime_split_edge.py --arm-jsonl /app/reports/overnight/cg674_liq10.jsonl \
    --arm-tag CO_core30_h5 --k 5 --horizon 5 --json-out /app/reports/overnight/cg676_regime.json'
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fillable_topk_expectancy import (  # noqa: E402
    db_connect, load_rows, price_series, enrich, apply_filters, baskets,
)
from fillable_expectancy import FEE_BUY, FEE_SELL, TAX_SELL  # noqa: E402

RT_PCT = (FEE_BUY + FEE_SELL + TAX_SELL) * 100.0


def tstat(xs):
    xs = [x for x in xs if x is not None and isinstance(x, float) and not math.isnan(x)]
    n = len(xs)
    if n < 3:
        return float("nan"), n, float("nan")
    m = float(np.mean(xs)); sd = float(np.std(xs, ddof=1))
    t = m / (sd / math.sqrt(n)) if sd > 0 else float("nan")
    return t, n, m


def regime_series(series, lookback):
    """풀 동일가중 일수익의 lookback 세션 누적수익(date→float). 진입일 종가까지 사용."""
    px = {}
    for code, s in series.items():
        px[code] = pd.Series(s["c"], index=[pd.Timestamp(d).date() for d in s["d"]], dtype="float64")
    mat = pd.DataFrame(px).sort_index()
    mat = mat.where(mat > 0)
    daily = mat.pct_change(fill_method=None).mean(axis=1, skipna=True)
    logc = np.log1p(daily.clip(-0.5, 0.5)).fillna(0.0).cumsum()
    reg = np.expm1(logc - logc.shift(lookback))
    return {d: float(v) for d, v in reg.dropna().items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm-jsonl", required=True)
    ap.add_argument("--arm-tag", default="")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--horizon", type=int, default=5)
    ap.add_argument("--min-value", type=float, default=5e9)
    ap.add_argument("--max-day-chg", type=float, default=25.0)
    ap.add_argument("--min-price", type=float, default=1000.0)
    ap.add_argument("--regime-lookback", type=int, default=20)
    ap.add_argument("--stride", type=int, default=0,
                    help="비중첩 세션 간격(0 = horizon). h>1 이면 겹침이 t 를 부풀린다 — 기본은 horizon.")
    ap.add_argument("--json-out", default="")
    a = ap.parse_args()

    rows, bad = load_rows(a.arm_jsonl, a.arm_tag)
    if not rows:
        print(f"[FAIL] 행 없음 dump={a.arm_jsonl} tag={a.arm_tag} bad={bad}", file=sys.stderr)
        return 2
    codes = sorted({r["code"] for r in rows})
    dmin = (pd.Timestamp(min(r["date"] for r in rows)) - pd.Timedelta(days=60)).date()
    dmax = (pd.Timestamp(max(r["date"] for r in rows)) + pd.Timedelta(days=40)).date()
    conn = db_connect()
    series = price_series(conn, codes, dmin, dmax)
    conn.close()

    kept, drop = enrich(rows, series, a.horizon, "close_h")
    ns = argparse.Namespace(exclude_limit_up=True, max_day_chg=a.max_day_chg,
                            min_value=a.min_value, min_price=a.min_price, max_price=None)
    filt, removed = apply_filters(kept, ns)
    if not filt:
        print("[FAIL] 필터 후 행 0", file=sys.stderr)
        return 2

    bk = baskets(filt, [a.k], RT_PCT)[a.k]
    pool = {}
    by_sess = defaultdict(list)
    for r in filt:
        by_sess[(r["fold"], r["date"])].append(r)
    for key, rs in by_sess.items():
        pool[key] = float(np.mean([r["gross_pct"] for r in rs])) - RT_PCT

    stride = a.stride or a.horizon
    all_dates = sorted({r["date"] for r in rows})
    keep_dates = {d for i, d in enumerate(all_dates) if (len(all_dates) - 1 - i) % stride == 0}

    reg = regime_series(series, a.regime_lookback)
    recs = []
    for key in sorted(set(bk) & set(pool)):
        d = pd.Timestamp(key[1]).date()
        if d not in reg or key[1] not in keep_dates:
            continue
        recs.append({"key": key, "date": str(d), "regime": reg[d],
                     "top": bk[key], "pool": pool[key],
                     "delta": bk[key] - pool[key], "n": len(by_sess[key])})
    if not recs:
        print("[FAIL] 레짐 결측으로 세션 0", file=sys.stderr)
        return 2

    def stat(rs):
        t, n, m = tstat([r["delta"] for r in rs])
        mt, _, mtop = tstat([r["top"] for r in rs])
        mp, _, mpool = tstat([r["pool"] for r in rs])
        return {"n": n, "delta": m, "t": t, "top": mtop, "pool": mpool,
                "pos_share": (sum(1 for r in rs if r["delta"] > 0) / len(rs) if rs else None)}

    up = [r for r in recs if r["regime"] > 0]
    dn = [r for r in recs if r["regime"] <= 0]
    out = {
        "dump": os.path.basename(a.arm_jsonl), "tag": a.arm_tag, "k": a.k, "horizon": a.horizon,
        "fee_round_trip_pct": RT_PCT, "rows": len(rows), "kept": len(filt),
        "filter_removed": removed, "sessions": len(recs),
        "first": recs[0]["date"], "last": recs[-1]["date"], "stride": stride,
        "all": stat(recs), "up": stat(up), "down": stat(dn),
        "up_half1": stat(up[: len(up) // 2]), "up_half2": stat(up[len(up) // 2:]),
        "down_half1": stat(dn[: len(dn) // 2]), "down_half2": stat(dn[len(dn) // 2:]),
    }
    # 사전등록 판정(CG676): 상승 Δ≥+0.5 & t≥2, 하락 Δ≤+0.1, 앞/뒤 절반 부호 동일 → 신호
    S = out["up"]; D = out["down"]
    cond = (S["delta"] is not None and S["delta"] >= 0.5 and S["t"] == S["t"] and S["t"] >= 2.0
            and D["delta"] is not None and D["delta"] <= 0.1)
    same_sign = all(x is not None and x > 0 for x in (out["up_half1"]["delta"], out["up_half2"]["delta"]))
    if cond and same_sign:
        out["verdict"] = "신호 — 레짐 의존 엣지(트레이더 리뷰 안건, 승격 아님)"
    elif S["n"] < 8 or D["n"] < 8:
        out["verdict"] = "판정불가 — 한쪽 레짐 표본 8 미만"
    else:
        out["verdict"] = "노이즈 — 레짐 축 종결"

    print(f"=== [CG676] 레짐 분해 · {out['dump']} · k{a.k} h{a.horizon} · 세션 {len(recs)} (stride {out['stride']}) "
          f"({out['first']}~{out['last']}) · 레짐 풀{a.regime_lookback}세션 ===")
    for lab in ("all", "up", "down"):
        s = out[lab]
        print(f"  {lab:4s} n={s['n']:3d} · top {s['top']:+.3f} · 풀 {s['pool']:+.3f} · "
              f"Δ{s['delta']:+.3f} (t {s['t']:.2f} · Δ>0 {s['pos_share']:.0%})")
    print(f"  상승 앞/뒤 {out['up_half1']['delta']:+.3f}/{out['up_half2']['delta']:+.3f} · "
          f"하락 앞/뒤 {out['down_half1']['delta']:+.3f}/{out['down_half2']['delta']:+.3f}")
    print(f"  판정: {out['verdict']}")

    if a.json_out:
        os.makedirs(os.path.dirname(a.json_out), exist_ok=True) if os.path.dirname(a.json_out) else None
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f"[ok] {a.json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
