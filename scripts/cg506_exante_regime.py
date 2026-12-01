#!/usr/bin/env python3
"""CG506 — ex-ante 국면 신호 탐색 (읽기 전용 계측기).

WHY(2026-11-26 CG505 실측): 배포가능 arm CO_smooth_d1_h5 의 풀 대비 Δ +0.996%p(t1.50)는
무작위 꼬리가 아니라 **국면 조건부**였다 — 하락국면(pool<0, 31세션) Δ +2.107(t2.77, 상위3 제거
후에도 +1.069 t2.04, 같은 런 대조군 대비 +1.253 t2.22), 상승국면(24세션) Δ −0.439(t−0.39).
즉 모델의 실체는 '하락장에서 덜 빠지는 선택'이다. 그런데 직전 stride 세션 풀수익을 ex-ante
프록시로 쓰면 Δ +0.619(t0.55)·spearman −0.007 로 **국면을 못 맞춘다** → 거래 규칙화 불가.
그래서 '진입 시점에 알 수 있는' 국면 신호 4종을 직접 채점한다(신호일 이전 날짜만 사용, 누수 0).

신호(모두 신호일 D **이전** 날짜의 일별 횡단면에서 계산):
  p5   : 최근 5거래일 일별 풀평균의 평균 (직전 5일 시장수익)
  p20  : 최근 20거래일 일별 풀평균의 평균
  br5  : 최근 5거래일 상승종목 비율 평균 (브레드스)
  dv20 : 최근 20거래일 풀평균의 표준편차 (실현변동성)

판독(사전 등록): 신호 s 로 게이트 ON(s ≤ 0) 세션의 Δ_pool 이 >0 & t≥2 이고 게이트 OFF 세션
Δ_pool 이 그보다 뚜렷이 낮으면 '거래 가능한 국면 필터', 아니면 '국면 타이밍 불가'.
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


def _auc(scores, labels):
    """label=1(하락국면) 을 score 가 작을수록 잘 맞히는지 → AUC(score 로 1 예측)."""
    pos = [s for s, y in zip(scores, labels) if y == 1]
    neg = [s for s, y in zip(scores, labels) if y == 0]
    if not pos or not neg:
        return None
    wins = sum(1.0 if p < n else 0.5 if p == n else 0.0 for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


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
        print("[FAIL] 행 없음", file=sys.stderr)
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


    by_date = defaultdict(list)
    for r in fa:
        by_date[r["date"]].append(r["gross_pct"])
    daily = {}
    for d, v in by_date.items():
        if len(v) < 10:
            continue
        daily[d] = {"mean": sum(v) / len(v),
                    "breadth": sum(1 for x in v if x > 0) / len(v)}
    dates = sorted(daily)

    def sig_before(d, back):
        """d 이전(미포함) 마지막 back 개 날짜의 일별 풀평균 목록."""
        i = None
        for j, dd in enumerate(dates):
            if dd >= d:
                i = j
                break
        if i is None:
            i = len(dates)
        return [daily[x]["mean"] for x in dates[max(0, i - back):i]], \
               [daily[x]["breadth"] for x in dates[max(0, i - back):i]]

    rows = []
    for k in keys:
        m5, b5 = sig_before(k[1], 5)
        m20, _ = sig_before(k[1], 20)
        if len(m5) < 3 or len(m20) < 10:
            continue
        p5 = sum(m5) / len(m5)
        p20 = sum(m20) / len(m20)
        br5 = sum(b5) / len(b5)
        mu = p20
        dv20 = math.sqrt(sum((x - mu) ** 2 for x in m20) / (len(m20) - 1))
        rows.append({"date": k[1], "pool": pool[k], "delta": basket[k] - pool[k],
                     "delta_ctl": (basket[k] - cbasket[k]) if k in cbasket else None,
                     "p5": p5, "p20": p20, "br5": br5, "dv20": dv20})

    def block(rs):
        if not rs:
            return {"n": 0}
        ds = [r["delta"] for r in rs]
        m, t = _t(ds)
        dc = [r["delta_ctl"] for r in rs if r["delta_ctl"] is not None]
        m2, t2 = _t(dc)
        return {"n": len(rs), "delta_mean": _r(m), "delta_t": _r(t, 2),
                "delta_median": _r(sorted(ds)[len(ds) // 2]),
                "pool_mean": _r(sum(r["pool"] for r in rs) / len(rs)),
                "pos": sum(1 for d in ds if d > 0), "neg": sum(1 for d in ds if d < 0),
                "delta_ctl_mean": _r(m2), "delta_ctl_t": _r(t2, 2)}

    out = {"metric_name": "cg506_exante_regime", "n_sessions": len(rows),
           "spec": {"k": a.k, "stride": a.stride, "exit": a.exit, "entry": a.entry,
                    "horizon": a.horizon, "fee_roundtrip_pct": round(rt_pct, 4),
                    "arm_tag": a.arm_tag, "control_tag": a.control_tag,
                    "signals": "신호일 이전 날짜만 사용(p5·p20·br5·dv20) · gate ON = 신호<=0"
                               "(br5 는 상승비율이라 gate ON = br5<=0.5)"},
           "all": block(rows), "signals": {}}

    for name, key_fn in (("p5", lambda r: r["p5"] <= 0),
                         ("p20", lambda r: r["p20"] <= 0),
                         ("br5", lambda r: r["br5"] <= 0.5),
                         ("dv20_high", lambda r: r["dv20"] >= sorted(x["dv20"] for x in rows)[len(rows) // 2])):
        on = [r for r in rows if key_fn(r)]
        off = [r for r in rows if not key_fn(r)]
        labels = [1 if r["pool"] < 0 else 0 for r in rows]
        sname = "dv20" if name.startswith("dv20") else name
        sc = [r[sname] if not name.startswith("dv20") else -r["dv20"] for r in rows]
        out["signals"][name] = {"gate_on": block(on), "gate_off": block(off),
                                "auc_predict_down_market": _r(_auc(sc, labels), 3),
                                "down_rate_on": _r(sum(1 for r in on if r["pool"] < 0) / len(on), 3) if on else None,
                                "down_rate_off": _r(sum(1 for r in off if r["pool"] < 0) / len(off), 3) if off else None}

    best = None
    for name, v in out["signals"].items():
        g = v["gate_on"]
        if not g.get("n"):
            continue
        if (g.get("delta_mean") or 0) > 0 and (g.get("delta_t") or 0) >= 2 \
                and (g.get("delta_ctl_t") or 0) >= 1 and (v.get("auc_predict_down_market") or 0.5) > 0.55:
            if best is None or (g["delta_t"] or 0) > (out["signals"][best]["gate_on"].get("delta_t") or 0):
                best = name
    out["verdict"] = (f"거래 가능한 국면 필터 후보: {best}" if best
                      else "국면 타이밍 불가(4신호 모두 gate Δ t<2 또는 AUC≤0.55)")
    out["verdict_rule"] = "gate_on Δ>0 & t≥2 & 대조군 t≥1 & 신호 AUC(하락국면 예측)>0.55"
    out["sessions"] = [{"date": r["date"], "pool": _r(r["pool"], 2), "delta": _r(r["delta"], 2),
                        "p5": _r(r["p5"], 2), "p20": _r(r["p20"], 2), "br5": _r(r["br5"], 3)}
                       for r in rows]

    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in out.items() if k != "sessions"}, ensure_ascii=False, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
