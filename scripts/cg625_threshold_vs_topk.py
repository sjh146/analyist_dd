#!/usr/bin/env python3
"""CG625 — 라이브 고정 문턱(conf>=0.55) vs 당일 상위 k 선택의 체결가능 순기대 짝 비교.

WHY: 실측(2026-12-02 01:2x, ml_predictions champ 11-10~11-30) 에서 고정 0.55 문턱이 하루에
고르는 종목 비율이 3.2%~17.7%(5.6배)로 요동했다 — confidence 의 날짜별 중앙값 자체가
0.194~0.310 으로 움직이므로 절대 문턱은 '무슨 날은 5배 많이 사는' 규칙이 된다.
forward_scorecard 는 날짜별 top-k 로 채점하는데, 라이브 트레이더가 고정 문턱을 쓴다면
백테스트와 선택 규칙이 다르다(패리티 위반). 이 스크립트는 같은 저장 예측 위에서 두 규칙을
같은 날짜·같은 체결성 필터로 짝 비교한다.

측정(읽기 전용, 재학습 없음):
  arm_topk    : 날짜별 confidence 상위 k (현행 스코어카드)
  arm_thr     : conf >= 문턱, 상한 k      ← 라이브 근사
  arm_thr_all : conf >= 문턱, 상한 없음
  pool        : 그날 체결가능 모집단 평균 (널 기준선)
수수료 왕복 0.21%p 차감(forward_scorecard 와 동일 상수), 체결성 필터도 동일(fillable_ok).

사전 등록 판정: arm_thr − pool Δ >= +0.1%p & t >= 2 & 앞/뒤 절반 both_positive → 문턱 규칙이
손해가 아니다(축 종결). Δ <= 0 이거나 절반 부호가 갈리면 '고정 문턱은 선택 규칙으로 부적합'
으로 기록하고 CG82(분위 문턱) 우선순위 근거로 쓴다.

사용(컨테이너): docker exec stock_xgboost_ml python /app/scripts/cg625_threshold_vs_topk.py
스모크:        python3 scripts/cg625_threshold_vs_topk.py --codes 40 --min-dates 1
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from forward_scorecard import (  # noqa: E402
    FEE_BUY, FEE_SELL, TAX_SELL, LIMIT_UP_PCT,
    _dedupe_latest, _pg_connect, fillable_ok,
)


def _net_stats(deltas):
    n = len(deltas)
    if n == 0:
        return {"n_dates": 0}
    mean = sum(deltas) / n
    sd = statistics.stdev(deltas) if n > 1 else None
    t = mean / (sd / math.sqrt(n)) if (sd and sd > 1e-9) else None
    half = n // 2
    split = None
    if half >= 1:
        a = sum(deltas[:half]) / half
        b = deltas[half:]
        split = [round(a * 100.0, 4), round((sum(b) / len(b)) * 100.0, 4) if b else None]
    return {
        "n_dates": n,
        "delta_mean_pct": round(mean * 100.0, 4),
        "delta_sd_pct": round(sd * 100.0, 4) if sd is not None else None,
        "delta_t": round(t, 4) if t is not None else None,
        "pos_dates": sum(1 for x in deltas if x > 0),
        "split_half_pct": split,
        "both_positive": bool(split and split[0] is not None and split[1] is not None
                              and split[0] > 0 and split[1] > 0),
    }


def _arm(by_date, fee_rt, pick):
    """pick(lst, date) -> [(conf,r)] 선택. 반환: 절대 순기대·Δ·선택수 통계."""
    nets, deltas, counts = [], [], []
    for d in sorted(by_date):
        lst = by_date[d]
        pool = [r for _, r, ok in lst if ok]
        if not pool:
            continue
        sel = pick(lst)
        pool_net = sum(pool) / len(pool) - fee_rt
        if not sel:
            # 신호 0 인 날: 미매수 → 초과수익 0 (현금) 으로 두고 Δ 를 0 로 기록하지 않는다.
            # (현금 보유의 기회비용은 pool 로 상계되므로 top-k 와 같은 자로 재려면 제외한다)
            continue
        net = sum(r for _, r in sel) / len(sel) - fee_rt
        nets.append(net)
        deltas.append(net - pool_net)
        counts.append(len(sel))
    st = _net_stats(deltas)
    st.update({
        "abs_net_mean_pct": round(sum(nets) / len(nets) * 100.0, 4) if nets else None,
        "sel_per_date_min": min(counts) if counts else None,
        "sel_per_date_median": statistics.median(counts) if counts else None,
        "sel_per_date_max": max(counts) if counts else None,
    })
    return st


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-conf", type=float, default=0.55, help="라이브 고정 문턱(기본 0.55)")
    ap.add_argument("--topk", type=int, default=10, help="당일 상위 k(기본 10)")
    ap.add_argument("--min-value", type=float, default=1e9)
    ap.add_argument("--max-day-chg", type=float, default=25.0)
    ap.add_argument("--model-version", default=None, help="ml_predictions.model_version 필터")
    ap.add_argument("--maxh", type=int, default=5)
    ap.add_argument("--codes", type=int, default=0, help="스모크: 앞 N 종목만")
    ap.add_argument("--min-dates", type=int, default=10, help="판정 최소 세션 수")
    ap.add_argument("--out", default="/app/reports/overnight/cg625_threshold_vs_topk.json")
    args = ap.parse_args()

    fee_rt = FEE_BUY + FEE_SELL + TAX_SELL
    conn = _pg_connect()
    cur = conn.cursor()
    cur.execute(
        "SELECT stock_code, prediction_date, model_version, confidence, created_at "
        "FROM ml_predictions WHERE confidence IS NOT NULL "
        + ("AND model_version = %s " if args.model_version else "")
        + "ORDER BY 1,2,5",
        ((args.model_version,) if args.model_version else ()),
    )
    preds = _dedupe_latest(cur.fetchall())
    if args.codes:
        keep = sorted({p[0] for p in preds})[: args.codes]
        ks = set(keep)
        preds = [p for p in preds if p[0] in ks]
    stocks = sorted({p[0] for p in preds})
    cur.execute(
        "SELECT stock_code, trade_date, close_price, trading_value FROM market_data "
        "WHERE close_price IS NOT NULL ORDER BY stock_code, trade_date"
    )
    closes, tvals, seq = defaultdict(dict), defaultdict(dict), defaultdict(list)
    for code, dt, px, tv in cur.fetchall():
        code = str(code)
        if args.codes and code not in set(stocks):
            continue
        d = str(dt)[:10]
        closes[code][d] = float(px)
        tvals[code][d] = float(tv) if tv is not None else None
        seq[code].append(d)
    conn.close()

    res = {"min_conf": args.min_conf, "topk": args.topk, "fee_roundtrip_pct": round(fee_rt * 100, 4),
           "n_preds": len(preds), "n_codes": len(stocks), "horizons": {}}
    for h in (1, args.maxh):
        by_date = defaultdict(list)
        skipped = 0
        for code, pdate, ver, conf in preds:
            days = seq.get(code)
            if not days:
                skipped += 1
                continue
            try:
                i = days.index(pdate)
            except ValueError:
                skipped += 1
                continue
            if i + h >= len(days):
                skipped += 1
                continue
            c0 = closes[code].get(days[i])
            c1 = closes[code].get(days[i + h])
            if not c0 or c1 is None:
                skipped += 1
                continue
            ok = fillable_ok(code, days, closes, tvals, i,
                             max_day_chg=args.max_day_chg, limit_up_pct=LIMIT_UP_PCT,
                             min_value=args.min_value)
            by_date[pdate].append((float(conf), c1 / c0 - 1.0, ok))

        arm_topk = _arm(by_date, fee_rt, lambda lst: sorted(
            [(c, r) for c, r, ok in lst if ok], key=lambda x: -x[0])[: args.topk])
        arm_thr = _arm(by_date, fee_rt, lambda lst: sorted(
            [(c, r) for c, r, ok in lst if ok and c >= args.min_conf], key=lambda x: -x[0])[: args.topk])
        arm_thr_all = _arm(by_date, fee_rt, lambda lst: sorted(
            [(c, r) for c, r, ok in lst if ok and c >= args.min_conf], key=lambda x: -x[0]))
        res["horizons"][f"h{h}"] = {
            "skipped": skipped,
            "dates": sorted(by_date),
            "arm_topk": arm_topk,
            "arm_thr": arm_thr,
            "arm_thr_all": arm_thr_all,
        }

    h1 = res["horizons"]["h1"]
    verdict = "표본부족"
    a = h1["arm_thr"]
    if a.get("n_dates", 0) >= args.min_dates:
        if (a["delta_mean_pct"] or 0) >= 0.1 and (a["delta_t"] or 0) >= 2 and a["both_positive"]:
            verdict = "문턱 규칙 유지 가능(Δ>=+0.1%p·t>=2·절반 both_positive)"
        else:
            verdict = "고정 문턱은 선택 규칙으로 부적합 — 분위(top-k) 문턱 근거(CG82)"
    res["verdict_h1_arm_thr"] = verdict

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps({"verdict": verdict, "h1": {k: h1[k] for k in ("arm_topk", "arm_thr", "arm_thr_all")}},
                     ensure_ascii=False, indent=1))
    print("out:", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
