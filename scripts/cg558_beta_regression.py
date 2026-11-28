#!/usr/bin/env python3
"""cg558 — top-k 순기대를 '풀수익 회귀'로 분해한다: 알파 vs 레버리지(베타).

WHY (2026-11-29 CG557 실측)
  최근 창(2026-08-26~11-09) h1 arm top-4 는 상승국면 +1.498%(t 4.36, 풀 대비 +0.678)
  · 하락국면 −2.201%(t −4.30, 풀 대비 −0.664) 로 **부호가 대칭**이었다. 이 모양은
  '선택 알파'와 '풀 베타>1 노출'을 구분하지 못한다(둘 다 대칭 초과를 만든다).
  두 점 추정으로는 beta≈1.4~1.6 · alpha≈+0.2%p 가 나오지만 SE 가 없다.

  그래서 세션별 (arm, pool) 쌍에 OLS y = alpha + beta·x 를 적합해
  alpha(%p/세션) · beta · 각 t 를 낸다. 체결성 필터·수수료는
  fillable_topk_expectancy.py 의 함수를 **그대로 import** 해 동일 규약을 유지한다
  (같은 필터/같은 rt_pct 아니면 값 비교가 무효).

읽는 법
  - beta ≈ 1 & alpha t ≥ 2  → 순수 알파(모델이 방향을 넘어선다)
  - beta > 1 & alpha t < 2  → 레버리지(노출 축소·현금 비중이 답)
  - beta < 1 & alpha > 0    → 하락 방어형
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
import fillable_topk_expectancy as fte  # noqa: E402


def ols(y: np.ndarray, x: np.ndarray) -> dict:
    """y = alpha + beta x + e 의 계수·표준오차(t)·R². 표본 < 4 면 판정불가."""
    n = len(y)
    if n < 4:
        return {"n": n, "verdict": "표본부족"}
    xm, ym = float(np.mean(x)), float(np.mean(y))
    sxx = float(np.sum((x - xm) ** 2))
    if sxx <= 0:
        return {"n": n, "verdict": "설명변수 분산 0"}
    beta = float(np.sum((x - xm) * (y - ym)) / sxx)
    alpha = ym - beta * xm
    resid = y - (alpha + beta * x)
    dof = n - 2
    s2 = float(np.sum(resid ** 2) / dof) if dof > 0 else float("nan")
    se_beta = math.sqrt(s2 / sxx) if sxx > 0 and s2 == s2 else float("nan")
    se_alpha = math.sqrt(s2 * (1.0 / n + xm ** 2 / sxx)) if s2 == s2 else float("nan")
    ss_tot = float(np.sum((y - ym) ** 2))
    r2 = 1.0 - float(np.sum(resid ** 2)) / ss_tot if ss_tot > 0 else float("nan")
    return {
        "n": n,
        "alpha_pct": round(alpha, 4),
        "alpha_t": round(alpha / se_alpha, 2) if se_alpha and se_alpha == se_alpha else None,
        "beta": round(beta, 4),
        "beta_t": round(beta / se_beta, 2) if se_beta and se_beta == se_beta else None,
        "r2": round(r2, 4),
        "resid_sd": round(math.sqrt(s2), 4) if s2 == s2 else None,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm-jsonl", required=True)
    ap.add_argument("--arm-tag", required=True)
    ap.add_argument("--k", type=int, default=4)
    ap.add_argument("--exit", default="next_open")
    ap.add_argument("--entry", default="close")
    ap.add_argument("--horizon", type=int, default=1)
    ap.add_argument("--min-value", type=float, default=5e9)
    ap.add_argument("--max-day-chg", type=float, default=25.0)
    ap.add_argument("--min-price", type=float, default=None)
    ap.add_argument("--max-price", type=float, default=None)
    ap.add_argument("--fee-buy", type=float, default=0.0005)
    ap.add_argument("--fee-sell", type=float, default=0.0005)
    ap.add_argument("--tax-sell", type=float, default=0.002)
    ap.add_argument("--date-from", default=None)
    ap.add_argument("--date-to", default=None)
    ap.add_argument("--rolling-alpha-days", type=int, default=0,
                    help="N>0 이면 세션 t 마다 **직전 N세션**만으로 alpha 를 추정해 "
                         "(t 시점에 알 수 있는) 알파 게이트를 만든다 — 배포 가능한 규칙 후보(CG559)")
    ap.add_argument("--rolling-across-folds", action="store_true", default=False,
                    help="알파 게이트의 히스토리를 폴드 경계 없이 날짜순으로 쓴다(실배포와 동일). "
                         "기본 OFF = 폴드 안에서만(각 폴드 앞 N세션은 게이트 불가)")
    ap.add_argument("--json-out", default=None)
    a = ap.parse_args(argv)

    rt_pct = (a.fee_buy + a.fee_sell + a.tax_sell) * 100.0
    rows, bad = fte.load_rows(a.arm_jsonl, a.arm_tag)
    if not rows:
        print(f"[FAIL] 태그 {a.arm_tag!r} 행 없음 (bad={bad})", file=sys.stderr)
        return 2
    codes = sorted({r["code"] for r in rows})
    dmin = min(r["date"] for r in rows)
    dmax = max(r["date"] for r in rows)
    d0 = (pd.Timestamp(dmin) - pd.Timedelta(days=6)).date()
    d1 = (pd.Timestamp(dmax) + pd.Timedelta(days=6 * (a.horizon + 2))).date()
    conn = fte.db_connect()
    series = fte.price_series(conn, codes, d0, d1)
    enriched, dropped = fte.enrich(rows, series, a.horizon, a.exit, a.entry)
    if a.date_from or a.date_to:
        lo = a.date_from or "0000-00-00"
        hi = a.date_to or "9999-12-31"
        enriched = [r for r in enriched if lo <= r["date"] <= hi]
    ns = argparse.Namespace(
        exclude_limit_up=True, max_day_chg=a.max_day_chg, min_value=a.min_value,
        min_price=a.min_price, max_price=a.max_price,
    )
    fa, n_filtered = fte.apply_filters(enriched, ns, on=True)
    if not fa:
        print("[FAIL] 필터 후 행 없음", file=sys.stderr)
        return 2
    arm_series = fte.baskets(fa, [a.k], rt_pct)[a.k]
    pool = fte.pool_series(fa, rt_pct)
    keys = sorted(set(arm_series) & set(pool), key=lambda kk: kk[1])
    y = np.array([arm_series[kk] for kk in keys], dtype=float)
    x = np.array([pool[kk] for kk in keys], dtype=float)
    out = {
        "metric_name": "cg558_beta_regression",
        "arm_tag": a.arm_tag, "k": a.k, "exit": a.exit, "entry": a.entry,
        "horizon": a.horizon, "fee_roundtrip_pct": round(rt_pct, 4),
        "date_from": a.date_from, "date_to": a.date_to,
        "rows": {"arm": len(rows), "enriched": len(enriched),
                 "filtered_out": n_filtered, "dropped_price": dropped},
        "n_sessions": len(keys),
        "sessions": {kk[1]: {"arm": round(arm_series[kk], 4), "pool": round(pool[kk], 4)}
                     for kk in keys},
        "overall": ols(y, x),
        "by_fold": {},
        "means": {"arm": round(float(np.mean(y)), 4) if len(y) else None,
                  "pool": round(float(np.mean(x)), 4) if len(x) else None},
    }
    for fold in sorted({kk[0] for kk in keys}):
        idx = [i for i, kk in enumerate(keys) if kk[0] == fold]
        out["by_fold"][str(fold)] = ols(y[idx], x[idx])

    N = a.rolling_alpha_days
    if N and N > 3:
        gate = {}
        if a.rolling_across_folds:
            order = sorted(range(len(keys)), key=lambda i: (keys[i][1], keys[i][0]))
            for pos in range(N, len(order)):
                hist = order[pos - N:pos]
                fit = ols(y[hist], x[hist])
                al = fit.get("alpha_pct")
                if al is not None:
                    gate[keys[order[pos]]] = al
        else:
            for fold in sorted({kk[0] for kk in keys}):
                idx = [i for i, kk in enumerate(keys) if kk[0] == fold]
                for pos in range(N, len(idx)):
                    hist = idx[pos - N:pos]
                    fit = ols(y[hist], x[hist])
                    al = fit.get("alpha_pct")
                    if al is None:
                        continue
                    gate[keys[idx[pos]]] = al
        if gate:
            on = [i for i, kk in enumerate(keys) if kk in gate and gate[kk] > 0]
            off = [i for i, kk in enumerate(keys) if kk in gate and gate[kk] <= 0]
            def blk(sel):
                if not sel:
                    return {"n_sessions": 0}
                ya, xa = y[sel], x[sel]
                dif = ya - xa
                sd = float(np.std(dif, ddof=1)) if len(dif) > 1 else float("nan")
                t = float(np.mean(dif) / (sd / math.sqrt(len(dif)))) if sd and sd == sd else None
                mid = len(sel) // 2
                return {"n_sessions": len(sel),
                        "arm_mean": round(float(np.mean(ya)), 4),
                        "pool_mean": round(float(np.mean(xa)), 4),
                        "excess_mean": round(float(np.mean(dif)), 4),
                        "excess_t": round(t, 2) if t is not None else None,
                        "pos_sessions": int(np.sum(dif > 0)),
                        "halves": [round(float(np.mean(ya[:mid])), 4) if mid else None,
                                   round(float(np.mean(ya[mid:])), 4) if len(ya) > mid else None]}
            out["rolling_gate"] = {
                "window": N, "threshold_alpha_pct": 0.0,
                "n_gated_sessions": len(gate),
                "on": blk(on), "off": blk(off),
                "note": "on = 직전 N세션 alpha>0 → 그 세션에 매매. 판정은 절대 순기대(arm_mean)로 한다.",
            }
    keys_out = ["n_sessions", "means", "overall", "by_fold"] + (
        ["rolling_gate"] if "rolling_gate" in out else [])
    print(json.dumps({k: out[k] for k in keys_out}, ensure_ascii=False, indent=1))
    if a.json_out:
        with open(a.json_out, "w") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
        print(f"[OK] {a.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
