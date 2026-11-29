#!/usr/bin/env python3
"""capital_topk_sim.py — 자본 제약(정수주·1주 최소단위) 하 계좌 수익률 시뮬레이터.

WHY (측정정합성)
  지금까지 모든 머니 지표(`fillable_topk_expectancy`)는 "세션 top-k **동일비중 %p 평균**"
  = **분수주(fractional share)** 가정이다. 실계좌는 자본 C 를 k 로 나눈 슬롯 예산으로
  **정수주**만 살 수 있고, 슬롯 예산보다 비싼 종목은 0주 = 매수 불가다.
  자본 24.7만원·k=4 면 슬롯 6.2만원 → 6.2만원 초과 종목은 한 주도 못 산다.
  따라서 "top-k 평균 +0.5%p" 가 계좌 수익률 +0.5% 가 아닐 수 있다(고가주만 골랐다면 0%).

측정 3종(같은 세션·같은 청산경로)
  A) fractional  : 현행 지표 재현 — top-k gross% 평균 − 왕복비용
  B) capital     : floor(슬롯예산/진입가)주 배정, 잔여 현금 수익 0. 수익률 = 순손익/자본×100
  C) 진단        : 슬롯 충전율·살 수 없어 버린 종목 수·top-k 진입가 분포

사용(컨테이너 안)
  docker exec stock_xgboost_ml sh -c 'cd /app && python scripts/capital_topk_sim.py \
      --arm-jsonl /app/reports/overnight/cg534_po.jsonl --arm-tag LBL_overnight_h1 \
      --k 4 --min-value 5e9 --exit next_open --entry close --horizon 1 \
      --fee-buy 0.0005 --fee-sell 0.0005 --tax-sell 0.002 \
      --capitals 250000,1000000,10000000,100000000 \
      --json-out /app/reports/overnight/cg561_capital_sim.json'

입력 스키마 = champion_robust_eval/wf_label_sweep --dump-preds jsonl
  {"exp","fold","date","code","y_true","y_pred","fwd_ret"}
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fillable_expectancy import FEE_BUY, FEE_SELL, TAX_SELL, session_stats  # noqa: E402
from fillable_topk_expectancy import (db_connect, load_rows, price_series,  # noqa: E402
                                      enrich, apply_filters, trailing_pool_gate)


def _vals(xs):
    return [x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))]


def halves(vals):
    n = len(vals)
    if n < 4:
        return None
    h = n // 2
    f, b = session_stats(vals[:h]), session_stats(vals[h:])
    return {"front": f.get("avg_pct"), "back": b.get("avg_pct"),
            "front_t": f.get("t_stat"), "back_t": b.get("t_stat")}


def sim_session(pick, capital, k, fees):
    """한 세션. pick = enrich 된 행 리스트(점수 내림차순 상위 k)."""
    fb, fs, tx = fees
    budget = capital / float(k)
    pnl = 0.0
    cost_sum = 0.0
    filled = 0
    unaffordable = 0
    lot_cost = []
    for r in pick:
        px = r["entry_px"]
        if not px or px <= 0:
            unaffordable += 1
            continue
        shares = int(budget // px)
        if shares <= 0:
            unaffordable += 1
            lot_cost.append(px)
            continue
        cost = shares * px
        gross = shares * r["exit_px"]
        net = gross - cost - cost * fb - gross * (fs + tx)
        pnl += net
        cost_sum += cost
        filled += 1
    return {
        "ret_pct": pnl / capital * 100.0,
        "filled": filled,
        "unaffordable": unaffordable,
        "deployed_frac": cost_sum / capital,
        "min_unaffordable_px": min(lot_cost) if lot_cost else None,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="자본 제약(정수주) top-k 계좌 수익률 시뮬레이터")
    ap.add_argument("--arm-jsonl", required=True)
    ap.add_argument("--arm-tag", required=True)
    ap.add_argument("--k", type=int, default=4)
    ap.add_argument("--entry", choices=("close", "next_open"), default="close")
    ap.add_argument("--exit", choices=("next_open", "next_close", "close_h", "open_h1", "same_day"),
                    default="next_open")
    ap.add_argument("--horizon", type=int, default=1)
    ap.add_argument("--min-value", type=float, default=None)
    ap.add_argument("--no-limit-up-filter", action="store_true")
    ap.add_argument("--fee-buy", type=float, default=FEE_BUY)
    ap.add_argument("--fee-sell", type=float, default=FEE_SELL)
    ap.add_argument("--tax-sell", type=float, default=TAX_SELL)
    ap.add_argument("--capitals", default="250000,1000000,10000000,100000000")
    ap.add_argument("--backfill", action="store_true",
                    help="1주도 못 사는 종목을 버리고 **순위 차순위**로 k 슬롯을 채운다(자본 인지 재배정)")
    ap.add_argument("--gate-rule", choices=("none", "trailing_pool"), default="none",
                    help="trailing_pool: 진입 시점에 알 수 있는 과거 N세션 풀수익>문턱 세션만 채점(CG582). "
                         "기본 none = 기존 동작 비트 동일")
    ap.add_argument("--gate-days", type=int, default=5)
    ap.add_argument("--gate-min-pct", type=float, default=0.0)
    ap.add_argument("--by-fold", action="store_true",
                    help="폴드별 계좌 통계를 by_fold 로 함께 낸다(CG586). 기본 OFF = 기존 산출 비트 동일")
    ap.add_argument("--date-from", default=None)
    ap.add_argument("--date-to", default=None)
    ap.add_argument("--json-out", default="data/reports/capital_topk_sim.json")
    a = ap.parse_args(argv)

    rows, bad = load_rows(a.arm_jsonl, a.arm_tag)
    if not rows:
        print(f"행 없음(tag={a.arm_tag}) — 태그 오타/덤프 경로 확인", file=sys.stderr)
        return 2
    if a.date_from or a.date_to:
        rows = [r for r in rows if (not a.date_from or r["date"] >= a.date_from)
                and (not a.date_to or r["date"] <= a.date_to)]
    codes = sorted({r["code"] for r in rows})
    dmin, dmax = min(r["date"] for r in rows), max(r["date"] for r in rows)

    conn = db_connect()
    try:
        series = price_series(conn, codes, dmin, dmax)
    finally:
        conn.close()

    rich, dropped = enrich(rows, series, a.horizon, a.exit, a.entry)
    ns = argparse.Namespace(exclude_limit_up=not a.no_limit_up_filter, max_day_chg=None,
                            min_value=a.min_value, min_price=None, max_price=None)
    rich, filtered_out = apply_filters(rich, ns, on=True)
    if not rich:
        print("필터 후 행 0 — min-value 를 확인", file=sys.stderr)
        return 2

    by_sess = defaultdict(list)
    for r in rich:
        by_sess[(r["fold"], r["date"])].append(r)
    sess_keys = sorted(by_sess)
    gate_info = None
    if a.gate_rule == "trailing_pool":
        g = trailing_pool_gate(rich, series, a.gate_days, a.gate_min_pct)
        on = {kk for kk, v in g.items() if v > a.gate_min_pct}
        before = len(sess_keys)
        sess_keys = [kk for kk in sess_keys if kk in on]
        gate_info = {"rule": a.gate_rule, "days": a.gate_days, "min_pct": a.gate_min_pct,
                     "n_sessions_before_gate": before, "n_sessions_on": len(sess_keys),
                     "n_gate_keys": len(g)}
        if not sess_keys:
            print("게이트 ON 세션 0 — 문턱/룩백 확인", file=sys.stderr)
            return 2
    fees = (a.fee_buy, a.fee_sell, a.tax_sell)
    rt_pct = sum(fees) * 100.0

    frac, dates = [], []
    per_cap = {float(c): {"ret": [], "deployed": [], "unaff_fill": [], "unaff": []}
               for c in a.capitals.split(",")}
    per_fold = defaultdict(lambda: {"ret": [], "deployed": [], "unaff_fill": [], "dates": []})
    pick_prices, unaff_prices = [], []
    for key in sess_keys:
        rs = sorted(by_sess[key], key=lambda x: -x["score"])
        if not rs:
            continue
        frac_pick = rs[:a.k]
        frac.append(sum(r["gross_pct"] for r in frac_pick) / len(frac_pick) - rt_pct)
        dates.append(key[1])
        for r in frac_pick:
            pick_prices.append(r["entry_px"])
        for cap, acc in per_cap.items():
            if a.backfill:
                budget = cap / float(a.k)
                pick, skipped = [], 0
                for r in rs:
                    px = r["entry_px"]
                    if px and px > 0 and int(budget // px) > 0 and len(pick) < a.k:
                        pick.append(r)
                    elif len(pick) < a.k:
                        skipped += 1
                    if len(pick) >= a.k:
                        break
                s = sim_session(pick, cap, a.k, fees)
                s["unaffordable"] = skipped
            else:
                s = sim_session(frac_pick, cap, a.k, fees)
            acc["ret"].append(s["ret_pct"])
            acc["deployed"].append(s["deployed_frac"])
            acc["unaff"].append(s["unaffordable"])
            acc["unaff_fill"].append(s["filled"] / float(a.k))
            if a.by_fold:
                pf = per_fold[(cap, key[0])]
                pf["ret"].append(s["ret_pct"])
                pf["deployed"].append(s["deployed_frac"])
                pf["unaff_fill"].append(s["filled"] / float(a.k))
                pf["dates"].append(key[1])
            if s["min_unaffordable_px"]:
                unaff_prices.append(s["min_unaffordable_px"])

    base = session_stats(frac, dates)
    base["halves"] = halves(frac)
    base["note"] = "현행 지표 재현: 세션 top-k 동일비중 gross% 평균 − 왕복비용(분수주 가정)"
    out = {
        "arm_jsonl": a.arm_jsonl, "arm_tag": a.arm_tag, "k": a.k,
        "entry": a.entry, "exit": a.exit, "horizon": a.horizon,
        "fee_roundtrip_pct": round(rt_pct, 4), "min_value": a.min_value,
        "rows": {"loaded": len(rows), "enriched": len(rich), "dropped_price": dropped,
                 "filtered_out": filtered_out, "bad_lines": bad},
        "n_sessions": len(frac),
        "date_range": [dates[0], dates[-1]] if dates else None,
        "pick_price_median": round(sorted(pick_prices)[len(pick_prices) // 2], 1)
        if pick_prices else None,
        "fractional": base,
        "gate": gate_info,
        "by_capital": {},
    }
    for cap, acc in sorted(per_cap.items()):
        st = session_stats(acc["ret"], dates)
        st["halves"] = halves(acc["ret"])
        st["slot_budget"] = round(cap / a.k, 0)
        st["deployed_frac_mean"] = round(sum(acc["deployed"]) / len(acc["deployed"]), 4)
        st["slots_filled_frac_mean"] = round(sum(acc["unaff_fill"]) / len(acc["unaff_fill"]), 4)
        st["sessions_with_unaffordable_pct"] = round(
            100 * sum(1 for u in acc["unaff"] if u > 0) / len(acc["unaff"]), 1)
        st["delta_vs_fractional_pct"] = round(st.get("avg_pct", 0) - base.get("avg_pct", 0), 4)
        out["by_capital"][str(int(cap))] = st

    if a.by_fold:
        out["by_fold"] = {}
        for (cap, fold), pf in sorted(per_fold.items(), key=lambda x: (x[0][0], str(x[0][1]))):
            st = session_stats(pf["ret"], pf["dates"])
            st["halves"] = halves(pf["ret"])
            st["slots_filled_frac_mean"] = round(sum(pf["unaff_fill"]) / len(pf["unaff_fill"]), 4)
            st["deployed_frac_mean"] = round(sum(pf["deployed"]) / len(pf["deployed"]), 4)
            st["date_range"] = [min(pf["dates"]), max(pf["dates"])] if pf["dates"] else None
            out["by_fold"].setdefault(str(int(cap)), {})[str(fold)] = st

    os.makedirs(os.path.dirname(a.json_out) or ".", exist_ok=True)
    with open(a.json_out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"arm={a.arm_tag} k={a.k} entry={a.entry} exit={a.exit} 세션={len(frac)} "
          f"({dates[0]}~{dates[-1]}) 왕복비용 {rt_pct:.2f}%p")
    print(f"  A) fractional  : {base.get('avg_pct'):+.4f}%p/세션 t {base.get('t_stat')} "
          f"sd {base.get('sd_pct')} 양세션 {base.get('pos_sessions_pct')}% halves {base['halves']}")
    for cap in sorted(per_cap):
        s = out["by_capital"][str(int(cap))]
        print(f"  B) 자본 {int(cap):>10,}원 슬롯 {s['slot_budget']:>9,.0f}원: "
              f"{s.get('avg_pct'):+.4f}%/세션 t {s.get('t_stat')} sd {s.get('sd_pct')} "
              f"Δ(frac) {s['delta_vs_fractional_pct']:+.4f} | 슬롯충전 {s['slots_filled_frac_mean']:.3f} "
              f"투입 {s['deployed_frac_mean']:.3f} 미매수세션 {s['sessions_with_unaffordable_pct']}% "
              f"halves {s['halves']}")
    print(f"  top-k 진입가 중앙값 {out['pick_price_median']:,}원 → {a.json_out}")
    if a.by_fold:
        for cap, folds in out["by_fold"].items():
            for fold, s in folds.items():
                print(f"  [fold {fold}] 자본 {cap}: {s.get('avg_pct'):+.4f}%/세션 t {s.get('t_stat')} "
                      f"n {s.get('n_sessions')} 충전 {s['slots_filled_frac_mean']:.3f} "
                      f"분할 {s['halves']['front'] if s['halves'] else '?'}/{s['halves']['back'] if s['halves'] else '?'} "
                      f"창 {s['date_range']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
