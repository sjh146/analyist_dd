#!/usr/bin/env python3
"""cg679_hold_rule.py — '보유 중복 금지' 규칙에서 top-k 같은-풀 엣지가 남는가.

WHY (CG678 실측 2026-12-05): liq250·200liq 덤프에서 top-k Δ의 72~83%가 상위 5종목이고
그 5종목은 세션마다 **반복 선택**된다(402340 9~19회 등). 실계좌 24.7만원·하루 k건 규칙에서는
같은 종목을 계속 사고팔 수 없다(보유 중 재선택 = 포지션 중복). 따라서 지금의 Δ는 '5종목
반복매수 착시'일 수 있다.

규칙(사전등록, CG679): 세션 t 에서 종목 c 를 고르려면 **직전 hold_days 세션에서 선택된 적이
없어야** 한다(폴드 내 날짜 정렬 기준). 널 기준선(같은 세션 풀평균)도 같은 제외집합으로
재계산한다 — 규칙만 추가하고 데이터·시드·필터는 동일.

판정(사전등록): hold 적용 후 k5 같은-풀 Δ ≥ +1.0 & t ≥ 2 & (상위5 제거 후 Δ ≥ +0.5 & t ≥ 1.5)
이면 '실현가능한 분산 엣지'. 미달이면 모델 랭킹 축을 돈 근거로 종결.

사용(컨테이너 안에서):
  docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/cg679_hold_rule.py \
    --arm-jsonl /app/reports/overnight/cg674_liq10.jsonl --arm-tag CO_core30_h5 \
    --k 5,10 --hold-days 5 --stride 5 --horizon 5 \
    --json-out /app/reports/overnight/cg679_hold.json'
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fillable_topk_expectancy as F  # noqa: E402


def hold_baskets(rows, k, hold_days, exclude_codes=frozenset()):
    """세션별 상위 k (직전 hold_days 세션 선택종목 제외) + 그 세션의 '미보유 풀평균'.

    반환: arm {key: net}, pool {key: net}, held_by_key {key: set}, picks {key: [rows]}
    """
    by_fold = {}
    for r in rows:
        if r["code"] in exclude_codes:
            continue
        by_fold.setdefault(r["fold"], {}).setdefault(r["date"], []).append(r)
    arm, pool, held_by_key, picks = {}, {}, {}, {}
    for fold, by_date in by_fold.items():
        dates = sorted(by_date)
        hist = []          # [(date, set(codes))] — 최근 선택
        for d in dates:
            rs = by_date[d]
            held = set()
            for _, s in hist[-hold_days:] if hold_days > 0 else []:
                held |= s
            cand = [r for r in rs if r["code"] not in held]
            if not cand:
                continue
            cand_sorted = sorted(cand, key=lambda x: -x["score"])
            pick = cand_sorted[:k]
            key = (fold, d)
            picks[key] = pick
            arm[key] = sum(p["gross_pct"] for p in pick) / len(pick)
            # 널: 같은 세션의 '미보유' 종목 동일비중(필터 통과분)
            pool[key] = sum(r["gross_pct"] for r in cand) / len(cand)
            held_by_key[key] = held
            hist.append((d, {p["code"] for p in pick}))
    return arm, pool, held_by_key, picks


def run(rows, k, hold_days, rt_pct, exclude_codes=frozenset()):
    arm, pool, _, picks = hold_baskets(rows, k, hold_days, exclude_codes)
    net_arm = {kk: v - rt_pct for kk, v in arm.items()}
    net_pool = {kk: v - rt_pct for kk, v in pool.items()}
    return {
        "k": k, "hold_days": hold_days, "excluded_codes": sorted(exclude_codes),
        "n_sessions": len(net_arm),
        "arm": F.stat(list(net_arm.values())),
        "pool": F.stat(list(net_pool.values())),
        "arm_halves": F.halves(net_arm),
        "paired_vs_pool": F.paired_stats(net_arm, net_pool),
        "_picks": picks, "_net_arm": net_arm, "_net_pool": net_pool,
    }


def top_codes(res, top_n=5):
    """세션별 (픽 net − 풀 net) 기여를 종목별로 합산 — 집중도 귀속."""
    contrib = {}
    for key, pick in res["_picks"].items():
        pnet = res["_net_pool"].get(key)
        if pnet is None:
            continue
        for p in pick:
            contrib[p["code"]] = contrib.get(p["code"], 0.0) + (p["gross_pct"] - pnet)
    tot = sum(contrib.values())
    ordered = sorted(contrib.items(), key=lambda kv: -kv[1])[:top_n]
    return [{"code": c, "contrib": round(v, 3)} for c, v in ordered], tot


def main(argv=None):
    ap = argparse.ArgumentParser(description="보유 중복 금지 규칙에서 top-k 같은-풀 엣지 재측정")
    ap.add_argument("--arm-jsonl", required=True)
    ap.add_argument("--arm-tag", required=True)
    ap.add_argument("--k", default="5,10")
    ap.add_argument("--hold-days", type=int, default=5)
    ap.add_argument("--stride", type=int, default=5)
    ap.add_argument("--horizon", type=int, default=5)
    ap.add_argument("--exit", default="close_h", choices=F.EXITS)
    ap.add_argument("--entry", default="close", choices=F.ENTRIES)
    ap.add_argument("--min-value", type=float, default=5e9)
    ap.add_argument("--max-day-chg", type=float, default=25.0)
    ap.add_argument("--json-out", default=None)
    a = ap.parse_args(argv)

    rows, bad = F.load_rows(a.arm_jsonl, a.arm_tag)
    if not rows:
        print(f"태그 '{a.arm_tag}' 행 0 — 있는 태그: {sorted(F.seen_tags(a.arm_jsonl))}", flush=True)
        return 2
    codes = {r["code"] for r in rows}
    dmin, dmax = min(r["date"] for r in rows), max(r["date"] for r in rows)
    conn = F.db_connect()
    series = F.price_series(conn, sorted(codes), dmin, dmax)
    e, drop = F.enrich(rows, series, a.horizon, a.exit, a.entry)
    rt_pct = (F.FEE_BUY + F.FEE_SELL + F.TAX_SELL) * 100.0

    filt = argparse.Namespace(exclude_limit_up=True, max_day_chg=a.max_day_chg,
                              min_value=a.min_value, min_price=None, max_price=None)
    fa, skipped = F.apply_filters(e, filt, on=True)
    keep = F.stride_keys(fa, a.stride)
    if keep is not None:
        fa = [r for r in fa if (r["fold"], r["date"]) in keep]

    out = {"arm_tag": a.arm_tag, "file": a.arm_jsonl,
           "rows": {"loaded": len(rows), "bad": bad, "enriched": len(e), "dropped": drop,
                    "filtered": len(fa), "filtered_out": skipped},
           "stride": a.stride, "exit": a.exit, "entry": a.entry, "horizon": a.horizon,
           "fee_roundtrip_pct": round(rt_pct, 4),
           "filter": {"min_value": a.min_value, "max_day_chg": a.max_day_chg},
           "results": {}}

    for k in [int(x) for x in a.k.split(",") if x.strip()]:
        base = run(fa, k, a.hold_days, rt_pct)
        top, tot = top_codes(base)
        top5 = frozenset(t["code"] for t in top)
        wo = run(fa, k, a.hold_days, rt_pct, exclude_codes=top5)
        # 규칙 없음(hold 0) 대조 — 같은 코드·같은 세션
        nohold = run(fa, k, 0, rt_pct)
        row = {
            "hold": {kk: vv for kk, vv in base.items() if not kk.startswith("_")},
            "hold_wo_top5": {kk: vv for kk, vv in wo.items() if not kk.startswith("_")},
            "no_hold": {kk: vv for kk, vv in nohold.items() if not kk.startswith("_")},
            "top5": top, "top5_contrib_sum": round(tot, 3),
        }
        out["results"][str(k)] = row
        print(f"k={k} hold={a.hold_days}d 세션 {base['n_sessions']}: "
              f"arm {base['arm']['mean']:+.3f}% 풀 {base['pool']['mean']:+.3f}% "
              f"Δ {base['paired_vs_pool']['delta_mean']:+.3f} (t {base['paired_vs_pool']['t']})", flush=True)
        print(f"     상위5 제거 후 Δ {wo['paired_vs_pool']['delta_mean']:+.3f} "
              f"(t {wo['paired_vs_pool']['t']}, 세션 {wo['n_sessions']}) · "
              f"규칙없음 Δ {nohold['paired_vs_pool']['delta_mean']:+.3f} (t {nohold['paired_vs_pool']['t']})", flush=True)

    if a.json_out:
        os.makedirs(os.path.dirname(a.json_out), exist_ok=True)
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1, default=str)
        print("saved", a.json_out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
