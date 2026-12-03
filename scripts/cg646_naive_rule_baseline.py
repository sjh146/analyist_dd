#!/usr/bin/env python3
"""CG646 — 모델 top-k vs 단순 규칙 top-k 의 체결가능 순기대 대조 (모델의 '가치' 측정).

WHY: 지금까지 모든 돈 지표의 널은 '그날 체결가능 풀 평균'(무작위 k 기대)이었다. 즉
"모델이 무작위보다 나은가"만 재고, "모델이 사람이 브로커 화면에서 고를 수 있는 단순 규칙보다
나은가"는 잰 적이 없다. 팔로우 실측(2026-12-02): 전방 h1 top-10 Δ(pool) +0.370%p(t 0.62) —
무작위 대비 우위가 유의하지 않다. 그렇다면 남는 질문은 규칙 대비 우위다. 이게 0 이면
모델은 라이브 선택에서 정보를 더하지 않는다(= AUC 최적화의 돈 환산이 없다).

측정(읽기 전용, 재학습 없음): ml_predictions 의 그날 후보 전 종목에 대해
  arm_model  : confidence 상위 k            (현행 스코어카드/라이브 선택)
  arm_value  : 당일 거래대금 상위 k         (단순 규칙 1 — 유동성)
  arm_chg    : 당일 등락률 상위 k           (단순 규칙 2 — 모멘텀/관심도 대용)
  arm_mom5   : 최근 5거래일 수익률 상위 k   (단순 규칙 3)
  arm_bottom : confidence 하위 k            (부호 검정용 — 모델이 역신호면 여기가 이긴다)
널 = 그날 체결가능 풀 평균. 수수료 왕복 0.21%p, 체결성 필터는 forward_scorecard 와 동일.

사전 등록 판정(변경 금지):
  ① 1차 비교는 h1 의 arm_value·arm_chg 두 규칙. 모델이 두 규칙 **모두**에 대해
     Δ(model−rule) ≥ +0.2%p & t ≥ 2 를 만족하면 '모델 > 단순 규칙' 확정.
  ② 한 규칙이라도 모델을 Δ ≥ +0.2%p & t ≥ 2 로 이기면 '모델은 그 규칙보다 정보가 없다'
     로 기록하고, 그 규칙을 라이브 선택의 대조 기준선으로 올린다(전략 변경은 승인).
  ③ 둘 다 t < 2 면 '구분 불가(노이즈)' — 모델 우위도 규칙 우위도 주장하지 않는다.
  표본: 세션 ≥ 20 (h1). 미달이면 판정불가.

사용(호스트):  python3 scripts/cg646_naive_rule_baseline.py --min-dates 20
스모크:        python3 scripts/cg646_naive_rule_baseline.py --codes 40 --min-dates 1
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


def _arm(by_date, fee_rt, key, reverse=True, k=10, needs=()):
    """key(row)->값. needs 에 든 값이 None 인 행은 그 arm 후보에서 제외(공정 비교)."""
    nets, deltas, counts = [], [], []
    for d in sorted(by_date):
        lst = by_date[d]
        pool = [r["ret"] for r in lst if r["ok"]]
        if not pool:
            continue
        cand = [r for r in lst if r["ok"] and all(r.get(f) is not None for f in needs)]
        cand.sort(key=lambda r: r[key], reverse=reverse)
        sel = cand[:k]
        if not sel:
            continue
        pool_net = sum(pool) / len(pool) - fee_rt
        net = sum(r["ret"] for r in sel) / len(sel) - fee_rt
        nets.append(net)
        deltas.append(net - pool_net)
        counts.append(len(sel))
    st = _net_stats(deltas)
    st.update({
        "abs_net_mean_pct": round(sum(nets) / len(nets) * 100.0, 4) if nets else None,
        "sel_per_date_median": statistics.median(counts) if counts else None,
    })
    return st


def _pair(by_date, fee_rt, arm_key, ctl_key, k=10, needs=(), ctl_needs=(), arm_reverse=True):
    """같은 날짜에서만 arm−ctl 짝 차이(날짜 교집합)."""
    diffs = []
    for d in sorted(by_date):
        lst = by_date[d]
        a = [r for r in lst if r["ok"] and all(r.get(f) is not None for f in needs)]
        b = [r for r in lst if r["ok"] and all(r.get(f) is not None for f in ctl_needs)]
        if not a or not b:
            continue
        a.sort(key=lambda r: r[arm_key], reverse=arm_reverse)
        b.sort(key=lambda r: r[ctl_key], reverse=True)
        na = sum(r["ret"] for r in a[:k]) / min(k, len(a))
        nb = sum(r["ret"] for r in b[:k]) / min(k, len(b))
        diffs.append(na - nb)
    return _net_stats(diffs)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topk", type=int, default=10)
    ap.add_argument("--min-value", type=float, default=1e9)
    ap.add_argument("--max-day-chg", type=float, default=25.0)
    ap.add_argument("--model-version", default=None)
    ap.add_argument("--codes", type=int, default=0, help="스모크: 앞 N 종목만")
    ap.add_argument("--min-dates", type=int, default=20)
    ap.add_argument("--out", default="/app/reports/overnight/cg646_naive_rule_baseline.json")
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
    sset = set(stocks)
    cur.execute(
        "SELECT stock_code, trade_date, close_price, trading_value FROM market_data "
        "WHERE close_price IS NOT NULL ORDER BY stock_code, trade_date"
    )
    closes, tvals, seq = defaultdict(dict), defaultdict(dict), defaultdict(list)
    for code, dt, px, tv in cur.fetchall():
        code = str(code)
        if code not in sset:
            continue
        d = str(dt)[:10]
        closes[code][d] = float(px)
        tvals[code][d] = float(tv) if tv is not None else None
        seq[code].append(d)
    conn.close()

    res = {"topk": args.topk, "fee_roundtrip_pct": round(fee_rt * 100, 4),
           # 2026-12-03 CG655: 실행 파라미터를 증거에 남긴다 — 같은 스크립트를 다른
           # 유동성 문턱(1e9 vs 5e9)·topk 로 돌린 결과가 구분되지 않던 문제(재현 불가).
           "params": {"min_value": args.min_value, "max_day_chg": args.max_day_chg,
                      "min_dates": args.min_dates, "model_version": args.model_version},
           "n_preds": len(preds), "n_codes": len(stocks), "horizons": {}}

    for h in (1, 5):
        by_date = defaultdict(list)
        for code, pdate, ver, conf in preds:
            days = seq.get(code)
            if not days:
                continue
            try:
                i = days.index(pdate)
            except ValueError:
                continue
            if i + h >= len(days) or i < 5:
                continue
            c0 = closes[code].get(days[i])
            c1 = closes[code].get(days[i + h])
            if not c0 or c1 is None:
                continue
            ok = fillable_ok(code, days, closes, tvals, i,
                             max_day_chg=args.max_day_chg, limit_up_pct=LIMIT_UP_PCT,
                             min_value=args.min_value)
            hist = [closes[code].get(days[i - j]) for j in range(0, 6)]
            if any(v is None for v in hist):
                continue
            row = {
                "conf": float(conf),
                "ret": c1 / c0 - 1.0,
                "ok": ok,
                "value": tvals[code].get(days[i]),
                "chg": c0 / hist[1] - 1.0,
                "mom5": c0 / hist[5] - 1.0,
            }
            by_date[pdate].append(row)

        arms = {
            "arm_model": _arm(by_date, fee_rt, "conf", True, args.topk),
            "arm_value": _arm(by_date, fee_rt, "value", True, args.topk, needs=("value",)),
            "arm_chg": _arm(by_date, fee_rt, "chg", True, args.topk),
            "arm_mom5": _arm(by_date, fee_rt, "mom5", True, args.topk),
            "arm_bottom": _arm(by_date, fee_rt, "conf", False, args.topk),
        }
        pairs = {
            "model_minus_value": _pair(by_date, fee_rt, "conf", "value", args.topk,
                                       ctl_needs=("value",)),
            "model_minus_chg": _pair(by_date, fee_rt, "conf", "chg", args.topk),
            "model_minus_mom5": _pair(by_date, fee_rt, "conf", "mom5", args.topk),
            "bottom_minus_model": _pair(by_date, fee_rt, "conf", "conf", args.topk,
                                        arm_reverse=False),
        }
        res["horizons"][f"h{h}"] = {"dates": len(by_date), "n_rows": sum(len(v) for v in by_date.values()),
                                    "arms": arms, "pairs": pairs}

    h1 = res["horizons"]["h1"]
    verdict = "표본부족"
    if h1["dates"] >= args.min_dates:
        mv = h1["pairs"]["model_minus_value"]
        mc = h1["pairs"]["model_minus_chg"]
        loses = [nm for nm, p in (("value", mv), ("chg", mc))
                 if (p.get("delta_mean_pct") or 0) <= -0.2 and (p.get("delta_t") or 0) <= -2]
        if loses:
            verdict = f"모델이 단순 규칙({','.join(loses)})보다 정보가 없다(Δ<=−0.2%p·t<=−2)"
        elif (mv.get("delta_mean_pct") or 0) >= 0.2 and (mv.get("delta_t") or 0) >= 2 and \
             (mc.get("delta_mean_pct") or 0) >= 0.2 and (mc.get("delta_t") or 0) >= 2:
            verdict = "모델 > 단순 규칙(두 1차 규칙 모두 Δ>=+0.2%p·t>=2)"
        else:
            verdict = "구분 불가(노이즈) — 모델 우위도 규칙 우위도 주장하지 않는다"
    res["verdict_h1"] = verdict

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps({"verdict": verdict, "h1": h1}, ensure_ascii=False, indent=1))
    print("out:", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
