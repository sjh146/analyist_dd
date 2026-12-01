#!/usr/bin/env python3
"""CG505 — 배포가능 arm 의 Δ 가 '하락국면 방어'인가 (읽기 전용 계측기).

WHY(2026-11-26 CG504 실측): 배포가능 arm CO_smooth_d1_h5 의 풀 대비 Δ +0.996%p(t1.50)가
상위3세션(2026-10-29·06-30·07-22)에 64.6% 실려 있고, 상위3 제거 시 +0.373(t0.63) = 꼬리 의존.
그런데 '꼬리'가 무작위가 아니라 **하락국면 세션에 몰려 있을 수 있다**. 그렇다면 신호의 정체는
'종목 선택'이 아니라 '풀 대비 방어'(CG442/CG445/CG446 계열 국면 게이트)이고, 축을 닫는 대신
국면 조건부로 다시 정의해야 한다.

같은 덤프·같은 스펙에서 세션을 그날 체결가능 풀평균 부호로 나눠 Δ 를 재측정한다.
사전 등록 판독 규칙:
  · 하락국면(pool<0) 세션 Δ 가 유의(t≥2)하고 상승국면 Δ 가 ≈0 → '국면 방어' 가설存活
  · 두 국면 모두 ≈0 이거나 하락국면에서도 t<2 → '종목선택 엣지 없음' → 축 종결
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fillable_topk_expectancy as F  # noqa: E402


def _t(vals):
    n = len(vals)
    if n < 2:
        return None, None
    m = sum(vals) / n
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / (n - 1))
    if sd == 0:
        return m, None
    return m, m / (sd / math.sqrt(n))


def _r(v, nd=4):
    return None if v is None else round(v, nd)


def _block(deltas, arms, pools):
    m, t = _t(deltas)
    am, at = _t(arms)
    pm, pt = _t(pools)
    return {"n": len(deltas), "delta_mean": _r(m), "delta_t": _r(t, 2),
            "arm_mean": _r(am), "arm_t": _r(at, 2),
            "pool_mean": _r(pm), "pool_t": _r(pt, 2),
            "pos": sum(1 for d in deltas if d > 0), "neg": sum(1 for d in deltas if d < 0),
            "delta_median": _r(sorted(deltas)[len(deltas) // 2]) if deltas else None}


def _spearman(x, y):
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        rk = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1
            for k in range(i, j + 1):
                rk[order[k]] = avg
            i = j + 1
        return rk

    if len(x) < 3:
        return None
    rx, ry = rank(x), rank(y)
    n = len(x)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return None if den == 0 else num / den


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm-jsonl", required=True)
    ap.add_argument("--arm-tag", default=None)
    ap.add_argument("--control-jsonl", required=True)
    ap.add_argument("--control-tag", default=None)
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--stride", type=int, default=5)
    ap.add_argument("--exit", default="close_h")
    ap.add_argument("--entry", default="next_open")
    ap.add_argument("--horizon", type=int, default=5)
    ap.add_argument("--json-out", default=None)
    a = ap.parse_args(argv)

    rt_pct = (F.FEE_BUY + F.FEE_SELL + F.TAX_SELL) * 100.0
    arm, _ = F.load_rows(a.arm_jsonl, a.arm_tag)
    ctl, _ = F.load_rows(a.control_jsonl, a.control_tag)
    if not arm or not ctl:
        print(f"[FAIL] 행 없음 arm={len(arm)} control={len(ctl)}", file=sys.stderr)
        return 2
    codes = sorted({r["code"] for r in arm} | {r["code"] for r in ctl})
    dmin = min(r["date"] for r in arm + ctl)
    dmax = max(r["date"] for r in arm + ctl)
    d0 = (F.pd.Timestamp(dmin) - F.pd.Timedelta(days=8)).date()
    d1 = (F.pd.Timestamp(dmax) + F.pd.Timedelta(days=8 * (a.horizon + 2))).date()
    conn = F.db_connect()
    series = F.price_series(conn, codes, d0, d1)
    conn.close()

    arm_e, _ = F.enrich(arm, series, a.horizon, a.exit, a.entry)
    ctl_e, _ = F.enrich(ctl, series, a.horizon, a.exit, a.entry)

    filt = argparse.Namespace(exclude_limit_up=True, max_day_chg=25.0,
                              min_value=1e9, min_price=None, max_price=None)
    fa, _ = F.apply_filters(arm_e, filt, on=True)
    fc, _ = F.apply_filters(ctl_e, filt, on=True)

    keep = F.stride_keys(fa, a.stride)
    basket = F.baskets(fa, [a.k], rt_pct)[a.k]
    pool = F.pool_series(fa, rt_pct)
    cbasket = F.baskets(fc, [a.k], rt_pct)[a.k]

    keys = [k for k in basket if k in pool and (keep is None or k in keep)]
    keys.sort(key=lambda x: (x[0], x[1]))

    down, up = [], []
    rows = []
    prev_in_fold = {}
    for k in keys:
        prior = prev_in_fold.get(k[0])
        rec = {"date": k[1], "fold": k[0], "pool": pool[k], "arm": basket[k],
               "delta": basket[k] - pool[k],
               "prior_pool": prior,
               "delta_ctl": (basket[k] - cbasket[k]) if k in cbasket else None}
        prev_in_fold[k[0]] = pool[k]
        rows.append(rec)
        (down if pool[k] < 0 else up).append(rec)

    def pack(rs):
        ds = [r["delta"] for r in rs]
        ar = [r["arm"] for r in rs]
        pl = [r["pool"] for r in rs]
        out = _block(ds, ar, pl)
        dc = [r["delta_ctl"] for r in rs if r["delta_ctl"] is not None]
        m, t = _t(dc)
        out["delta_ctl_mean"] = _r(m)
        out["delta_ctl_t"] = _r(t, 2)
        return out

    res = {
        "metric_name": "cg505_regime_split",
        "spec": {"k": a.k, "stride": a.stride, "exit": a.exit, "entry": a.entry,
                 "horizon": a.horizon, "fee_roundtrip_pct": round(rt_pct, 4),
                 "arm_tag": a.arm_tag, "control_tag": a.control_tag,
                 "regime_def": "세션 체결가능 풀평균(pool) <0 = 하락국면, >=0 = 상승국면",
                 "exante_def": "직전 stride 세션(같은 폴드)의 풀평균 <0 = ex-ante 하락국면"},
        "all": pack(rows),
        "down_market": pack(down),
        "up_market": pack(up),
        "prior_down": pack([r for r in rows if r["prior_pool"] is not None and r["prior_pool"] < 0]),
        "prior_up": pack([r for r in rows if r["prior_pool"] is not None and r["prior_pool"] >= 0]),
        "spearman_pool_vs_delta": _r(_spearman([r["pool"] for r in rows],
                                               [r["delta"] for r in rows]), 3),
        "spearman_priorpool_vs_delta": _r(_spearman(
            [r["prior_pool"] for r in rows if r["prior_pool"] is not None],
            [r["delta"] for r in rows if r["prior_pool"] is not None]), 3),
        "dominant_sessions": sorted(
            [{"date": r["date"], "pool": _r(r["pool"], 3), "prior_pool": _r(r["prior_pool"], 3),
              "arm": _r(r["arm"], 3), "delta": _r(r["delta"], 3)} for r in rows],
            key=lambda x: -(x["delta"] or 0))[:5],
        "session_rows": [{"date": r["date"], "fold": r["fold"], "pool": _r(r["pool"], 3),
                          "arm": _r(r["arm"], 3), "delta": _r(r["delta"], 3)} for r in rows],
    }
    dd = res["down_market"]
    ud = res["up_market"]
    pd_ = res["prior_down"]
    if (dd["delta_mean"] or 0) > 0 and (dd["delta_t"] or 0) >= 2 and (pd_.get("delta_t") or 0) >= 2:
        res["verdict"] = "국면 방어 생존(ex-post + ex-ante 프록시 모두 유의)"
    elif (dd["delta_mean"] or 0) > 0 and (dd["delta_t"] or 0) >= 2:
        res["verdict"] = "ex-post 하락국면에만 유의 — ex-ante 프록시 미달(거래 규칙화 불가)"
    elif (dd["delta_t"] or 0) < 2 and (ud["delta_t"] or 0) < 2:
        res["verdict"] = "종목선택 엣지 없음(양 국면 모두 t<2)"
    else:
        res["verdict"] = "혼합/판정보류(두 국면 중 하나만 근접)"
    res["verdict_rule"] = ("ex-post: 하락국면 Δ>0&t≥2 & 상승국면 t<2 · "
                           "ex-ante(직전 stride 세션 풀<0) Δ>0&t≥2 → 국면 방어 / 양쪽 t<2 → 엣지 없음")

    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
