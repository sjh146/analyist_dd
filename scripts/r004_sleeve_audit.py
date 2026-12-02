#!/usr/bin/env python3
"""R004 슬리브 파라미터 결합 검정 — ASK011 의 (등락률 3.45~8% · 100~300억 우선 · 등락률 작은 순)을
그대로 적용했을 때 909일 실측이 어떻게 바뀌는지 측정한다(추측 금지).

WHY(ASK011): 근거 리포트(reports/r004_refine_latest.json)는 **단일 축**으로만 잘라 본 값이다.
  · 등락률 상한 8% 는 chg 구간 평균(+0.174/+0.170 vs 12~25% -0.090)에서 나온 판단
  · 거래대금 100~300억 은 tv 구간 평균(+0.179)에서 나온 판단
  · 포트폴리오 K=3 70.0% 연율은 **3.45~25% 전 구간 + 등락률 최소** 조합의 값
즉 세 조건을 **동시에** 걸었을 때의 성과는 아직 아무도 재지 않았다. 축을 겹치면
후보 수가 줄고(하루 후보 0건 위험) 선별 결과가 달라지므로, 포워드 원장에 규칙을 박기 전에
같은 909일·같은 비용(0.18%)으로 결합 구성을 재측정한다.

측정 구성(모두 등락률 오름차순 선별, 동률 코드 오름차순, 동일가중, 매일 100% 회전):
  base25      등락률 3.45~25% · 거래대금 50억+            (현 포워드 원장 규칙 = ASK010 기준선)
  cap8        등락률 3.45~8%   · 거래대금 50억+
  cap8_tvprio 등락률 3.45~8%   · 100~300억 우선(없으면 50억+ 전체)   ← ASK011 요청안
  cap8_tvhard 등락률 3.45~8%   · 거래대금 100~300억 하드 필터
  추가로 breadth(당일 상승종목비율) >= 55% / 60% 필터를 각 구성에 얹은 변형을 함께 잰다
  (ASK011 의 국면 필터 주장을 결합 상태에서 확인만 한다 — 원장 규칙에는 넣지 않는다).

K=1(현 슬리브)과 K=3(승인 대기 확대안) 둘 다 잰다. K 는 자본 배분 문제이고,
여기서는 "같은 규칙에서 종목 수만 늘렸을 때" 분산 효과를 보기 위함이다.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from datetime import datetime

import psycopg2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from entry_rule_backtest import get_conn
from overnight_backtest import (
    COST,
    EXCLUDE_LABEL,
    LIMIT_CHG,
    MIN_CLOSE,
    classify_day,
    fetch_rows,
    make_row,
    stats_for,
    variant_return,
)
from r004_refine import assign_terciles, daily_return, sim_metrics

CHG_MIN = 0.0345
CHG_CAP = 0.08
TV_LOW = 10_000_000_000.0
TV_HIGH = 30_000_000_000.0
BREADTH_GATES = (None, 0.55, 0.60)
KS = (1, 3)
OUT_JSON = "/home/jhshi/analyist_dd/data/reports/r004_sleeve_audit_latest.json"


def tv_tier(tv: float) -> int:
    """거래대금 우선순위 등급 — 0=100~300억, 1=그 외(50~100억·300억+)."""
    return 0 if TV_LOW <= tv < TV_HIGH else 1


def build_day_cands(rows, start, end, min_tv):
    """D일 후보 목록 + breadth 시계열(리포트 기준과 동일 규칙: 상하한·저유동 제외).

    fetch_rows 의 trade_date 는 `::text` 라 문자열 비교로 구간을 자른다(원본 run 과 동일).
    """
    start_s, end_s = str(start), str(end)
    excluded = {k: 0 for k in EXCLUDE_LABEL}
    excluded["chg_low"] = 0
    days: dict = {}
    dropped = 0
    for t in rows:
        row = make_row(t)
        if not start_s <= row["d"] <= end_s:
            continue
        status, reason = classify_day(row, min_tv)
        if status != "ok":
            excluded[reason] += 1
            continue
        day = days.setdefault(row["d"], {"adv": 0, "tot": 0, "cands": []})
        day["tot"] += 1
        if row["chg"] > 0:
            day["adv"] += 1
        if row["chg"] < CHG_MIN:
            excluded["chg_low"] += 1
            continue
        s1 = variant_return(row, "S1")
        if s1 is None:
            dropped += 1
            continue
        day["cands"].append(
            {
                "code": row["stock_code"],
                "chg": row["chg"],
                "tv": row["trading_value"],
                "s1": s1[0],
                "susp": row["next_open"] == 0.0,
            }
        )
    return days, excluded, dropped


def filter_cands(cands, chg_cap, tv_mode):
    """구성별 후보 추리기 — chg_cap(상한)과 거래대금 모드(all|hard)."""
    out = []
    for c in cands:
        if chg_cap is not None and c["chg"] >= chg_cap:
            continue
        if tv_mode == "hard" and not (TV_LOW <= c["tv"] < TV_HIGH):
            continue
        out.append(c)
    return out


def rank(cands, tv_prio: bool):
    """선별 순서 — 등락률 오름차순(동률 차이는 tv_prio 면 100~300억 먼저, 그다음 코드)."""
    if tv_prio:
        return sorted(cands, key=lambda c: (tv_tier(c["tv"]), c["chg"], c["code"]))
    return sorted(cands, key=lambda c: (c["chg"], c["code"]))


def decomposition(ordered_days, days):
    """'100~300억 우위'가 선별 규칙과 상호작용하는지 분해 — 등락률을 통제한 뒤의 거래대금 효과.

    리포트의 tv 구간 평균은 **등락률 분포가 섞인** 값이다. 선별 규칙은 등락률 최소를 고르므로
    거래대금 우선을 넣으면 픽의 등락률이 올라간다. 그래서 (i) 최소등락률 픽의 tv 등급별 성과,
    (ii) 등락률 구간 안에서의 tv 등급별 성과를 함께 잰다. (ii)에서 tv 효과가 사라지면
    tv 우위는 등락률 교란(confounding)이고 선별 우선순위로 쓸 수 없다는 뜻이다.
    """
    picks = {"tier0": [], "tier1": []}
    buckets = ((0.0345, 0.05), (0.05, 0.08), (0.08, 0.12), (0.12, LIMIT_CHG))
    within = {f"{lo:.4f}-{hi:.2f}": {"tier0": [], "tier1": []} for lo, hi in buckets}
    for d in ordered_days:
        cands = days[d]["cands"]
        if not cands:
            continue
        pick = sorted(cands, key=lambda c: (c["chg"], c["code"]))[0]
        key = "tier0" if tv_tier(pick["tv"]) == 0 else "tier1"
        picks[key].append(pick["s1"])
        for lo, hi in buckets:
            if lo <= pick["chg"] < hi:
                within[f"{lo:.4f}-{hi:.2f}"][key].append(pick["s1"])
                break
    return {
        "min_chg_pick_by_tv_tier": {k: stats_for(v, [1] * len(v)) for k, v in picks.items()},
        "min_chg_pick_by_chg_bucket": {
            b: {k: stats_for(v, [1] * len(v)) for k, v in grp.items()} for b, grp in within.items()
        },
    }


def run_config(ordered_days, days, breadth, chg_cap, tv_mode, tv_prio, k, breadth_gate):
    """한 구성 시뮬 — 일수익률 시계열과 픽 통계."""
    daily = []
    trading_days = 0
    picked_rows = []
    empty_days = 0
    for i, d in enumerate(ordered_days):
        if breadth_gate is not None and breadth[i] < breadth_gate:
            daily.append(0.0)
            continue
        cands = filter_cands(days[d]["cands"], chg_cap, tv_mode)
        ordered = rank(cands, tv_prio)
        picked = ordered[: min(k, len(ordered))]
        if not picked:
            empty_days += 1
        else:
            trading_days += 1
            picked_rows.extend(picked)
        daily.append(daily_return(picked))
    metrics = sim_metrics(daily, trading_days)
    per_trade = stats_for([c["s1"] for c in picked_rows], [1] * len(picked_rows))
    tier0 = sum(1 for c in picked_rows if tv_tier(c["tv"]) == 0)
    return {
        "metrics": metrics,
        "per_trade": per_trade,
        "empty_days": empty_days,
        "picked_tier0_share": (tier0 / len(picked_rows)) if picked_rows else None,
        "picked_chg_mean": statistics.fmean(c["chg"] for c in picked_rows) if picked_rows else None,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="R004 슬리브 파라미터 결합 검정")
    ap.add_argument("--start", default="2023-01-01")
    ap.add_argument("--end", default="2026-09-23")
    ap.add_argument("--min-tv", type=float, default=5_000_000_000.0)
    ap.add_argument("--json", default=OUT_JSON)
    args = ap.parse_args(argv)

    start = datetime.fromisoformat(args.start).date()
    end = datetime.fromisoformat(args.end).date()

    conn = get_conn()
    try:
        rows, counter = fetch_rows(conn, start, end)
        days, excluded, dropped = build_day_cands(rows, start, end, args.min_tv)
        source_rows = counter[0] if counter else None
    finally:
        conn.close()
    if not days:
        print("[audit] 후보일 없음", file=sys.stderr)
        return 1
    ordered_days = sorted(days)
    breadth = [days[d]["adv"] / days[d]["tot"] for d in ordered_days]

    configs = (
        ("base25", 0.0345 + LIMIT_CHG, "all", False, "등락률 3.45~25% · 50억+ (현 원장)"),
        ("cap8", CHG_CAP, "all", False, "등락률 3.45~8% · 50억+"),
        ("cap8_tvprio", CHG_CAP, "all", True, "등락률 3.45~8% · 100~300억 우선 (ASK011안)"),
        ("cap8_tvhard", CHG_CAP, "hard", False, "등락률 3.45~8% · 100~300억 하드"),
    )

    out = []
    for key, cap, mode, prio, label in configs:
        cap_arg = None if key == "base25" else cap
        for gate in BREADTH_GATES:
            for k in KS:
                res = run_config(ordered_days, days, breadth, cap_arg, mode, prio, k, gate)
                m = res["metrics"]
                pt = res["per_trade"]
                out.append(
                    {
                        "config": key,
                        "label": label,
                        "breadth_gate": gate,
                        "k": k,
                        "days": m["days"],
                        "trading_days": m["trading_days"],
                        "empty_days": res["empty_days"],
                        "annual_return_geom": m["annual_return_geom"],
                        "max_dd": m["max_dd"],
                        "sharpe": m["sharpe"],
                        "day_win_rate": m["win_rate"],
                        "per_trade_n": pt["n"],
                        "per_trade_mean": pt["mean"],
                        "per_trade_t": pt["t"],
                        "tier0_share": res["picked_tier0_share"],
                        "picked_chg_mean": res["picked_chg_mean"],
                    }
                )
                print(
                    "{:<12} gate={:<4} K={} · 연율 {:>7} · DD {:>7} · Sharpe {:>5} · 거래일 {:>4}/{} · "
                    "빈날 {:>3} · 건당 {:>7}(t={:>5}) · 300억미만비중 {:>5}".format(
                        key,
                        "-" if gate is None else f"{gate:.2f}",
                        k,
                        "-" if m["annual_return_geom"] is None else f"{m['annual_return_geom'] * 100:.1f}%",
                        "-" if m["max_dd"] is None else f"{m['max_dd'] * 100:.1f}%",
                        "-" if m["sharpe"] is None else f"{m['sharpe']:.2f}",
                        m["trading_days"],
                        m["days"],
                        res["empty_days"],
                        "-" if pt["mean"] is None else f"{pt['mean'] * 100:+.3f}%",
                        "-" if pt["t"] is None else f"{pt['t']:+.2f}",
                        "-" if res["picked_tier0_share"] is None else f"{res['picked_tier0_share'] * 100:.0f}%",
                    )
                )

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "why": "ASK011 결합 구성 재측정 — 단일 축 근거를 동시 적용했을 때의 909일 실측",
        "params": {
            "start": args.start,
            "end": args.end,
            "min_tv": args.min_tv,
            "cost": COST,
            "chg_min": CHG_MIN,
            "chg_cap": CHG_CAP,
            "tv_tier": [TV_LOW, TV_HIGH],
            "min_close": MIN_CLOSE,
            "ks": list(KS),
            "breadth_gates": [g for g in BREADTH_GATES],
        },
        "universe": {
            "days": len(ordered_days),
            "candidate_stock_days": sum(len(days[d]["cands"]) for d in ordered_days),
            "dropped_s1": dropped,
            "excluded": excluded,
            "source_rows": source_rows,
        },
        "results": out,
        "decomposition": decomposition(ordered_days, days),
    }
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    with open(args.json, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    dec = payload["decomposition"]
    print("\n[분해] 최소등락률 픽의 거래대금 등급별 성과 (등락률 통제 전)")
    for tier, st in dec["min_chg_pick_by_tv_tier"].items():
        print(
            "  {:<6} n={:>4} 건당 {:>8} t={:>5}".format(
                tier,
                st["n"],
                "-" if st["mean"] is None else f"{st['mean'] * 100:+.3f}%",
                "-" if st["t"] is None else f"{st['t']:+.2f}",
            )
        )
    print("[분해] 등락률 구간 안에서의 거래대금 등급별 성과 (등락률 통제 후)")
    for bucket, grp in dec["min_chg_pick_by_chg_bucket"].items():
        cells = []
        for tier, st in grp.items():
            cells.append(
                "{} n={} {}".format(
                    tier,
                    st["n"],
                    "-" if st["mean"] is None else f"{st['mean'] * 100:+.3f}%",
                )
            )
        print("  {:<12} {}".format(bucket, " · ".join(cells)))
    print(f"[audit] {args.json}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
