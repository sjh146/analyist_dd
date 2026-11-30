
"""cg610_tail_check.py — CG610 사전등록 ② 의 **프록시** 계산기(읽기 전용).

무엇: wf_label_sweep --dump-preds JSONL({exp,fold,date,code,y_true,y_pred,fwd_ret})을 arm 별로
읽어, 매 날짜마다
  · top30% (점수 상위 30%) 평균 선행수익 − 그날 풀 평균
  · top10% (점수 상위 10%) 평균 − 그날 풀 평균   ← '꼬리 노출'이 목적인 지표
  · 중앙값 차이(모델이 '흔한 승자'를 고르는지)
를 구하고 날짜별 시계열의 t 통계를 낸다(비중첩 보정: --overlap-block 으로 날짜를 h 간격으로 솎음).

⚠ 이 값은 **수수료 미차감·체결성 미필터 프록시**다. 돈 판정은 fillable_topk_expectancy 의
   순기대(%p/세션)로 따로 내야 한다(스킬 최우선 규칙 3).

사용(컨테이너):
  docker exec stock_xgboost_ml python /app/scripts/cg610_tail_check.py \
      --preds /app/reports/overnight/cg610_preds.jsonl --overlap-block 5 --json-out /app/reports/overnight/cg610_tail.json
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict


def _tstat(xs):
    xs = [float(x) for x in xs]
    n = len(xs)
    if n < 2:
        return float("nan"), float("nan")
    mu = sum(xs) / n
    var = sum((x - mu) ** 2 for x in xs) / (n - 1)
    sd = math.sqrt(var)
    return mu, (mu / (sd / math.sqrt(n)) if sd > 0 else float("nan"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preds", required=True)
    ap.add_argument("--top-frac", type=float, default=0.30)
    ap.add_argument("--tail-frac", type=float, default=0.10)
    ap.add_argument("--overlap-block", type=int, default=5,
                    help="날짜를 이 간격으로 솎아 비중첩화(h 와 같은 값을 권장)")
    ap.add_argument("--json-out", default=None)
    a = ap.parse_args()

    rows = []
    bad_lines = 0
    with open(a.preds) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                bad_lines += 1
                continue
            if r.get("y_true") is None:
                continue
            fw = r.get("fwd_ret")
            if fw is None or (isinstance(fw, float) and math.isnan(fw)):
                continue
            rows.append((r["exp"], str(r["date"]), float(r["y_pred"]), float(fw)))

    dates = sorted({d for _e, d, _p, _f in rows})
    keep = set(dates[:: max(1, a.overlap_block)])

    out = {}
    for exp in sorted({e for e, _d, _p, _f in rows}):
        by_date = defaultdict(list)
        for e, d, p, fw in rows:
            if e == exp and d in keep:
                by_date[d].append((p, fw))
        d_top, d_tail, d_med = [], [], []
        n_dates = 0
        for d, lst in by_date.items():
            if len(lst) < 10:
                continue
            lst.sort(key=lambda t: t[0], reverse=True)
            n = len(lst)
            pool_mean = sum(x[1] for x in lst) / n
            pool = sorted(x[1] for x in lst)
            pool_med = pool[n // 2]
            kt = max(1, int(round(n * a.top_frac)))
            ka = max(1, int(round(n * a.tail_frac)))
            top_mean = sum(x[1] for x in lst[:kt]) / kt
            tail_mean = sum(x[1] for x in lst[:ka]) / ka
            top_med = sorted(x[1] for x in lst[:kt])[kt // 2]
            d_top.append((top_mean - pool_mean) * 100.0)
            d_tail.append((tail_mean - pool_mean) * 100.0)
            d_med.append((top_med - pool_med) * 100.0)
            n_dates += 1
        mu_t, t_t = _tstat(d_top)
        mu_a, t_a = _tstat(d_tail)
        mu_m, t_m = _tstat(d_med)
        pos_t = sum(1 for x in d_top if x > 0)
        pos_a = sum(1 for x in d_tail if x > 0)
        out[exp] = {
            "n_dates": n_dates,
            "top30_mean_delta_pct": round(mu_t, 4) if mu_t == mu_t else None,
            "top30_t": round(t_t, 2) if t_t == t_t else None,
            "top30_pos_dates": pos_t,
            "top10_mean_delta_pct": round(mu_a, 4) if mu_a == mu_a else None,
            "top10_t": round(t_a, 2) if t_a == t_a else None,
            "top10_pos_dates": pos_a,
            "top30_median_delta_pct": round(mu_m, 4) if mu_m == mu_m else None,
            "top30_median_t": round(t_m, 2) if t_m == t_m else None,
            "overlap_block": a.overlap_block,
            "note": "수수료 미차감·체결성 미필터 프록시 — 돈 판정은 fillable_topk_expectancy",
        }

    if bad_lines:
        print(f"경고: 파싱 실패 {bad_lines}행(무시)")

    for exp, v in out.items():
        print(f"[{exp}] 날짜 {v['n_dates']} · top30 Δ {v['top30_mean_delta_pct']}%p "
              f"(t {v['top30_t']}, +{v['top30_pos_dates']}) · top10 Δ {v['top10_mean_delta_pct']}%p "
              f"(t {v['top10_t']}, +{v['top10_pos_dates']}) · 중앙값 Δ {v['top30_median_delta_pct']}%p "
              f"(t {v['top30_median_t']})")
    if a.json_out:
        with open(a.json_out, "w") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f"저장: {a.json_out}")


if __name__ == "__main__":
    main()
