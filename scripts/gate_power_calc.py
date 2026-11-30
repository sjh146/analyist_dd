#!/usr/bin/env python3
"""gate_power_calc.py — 돈 게이트 문턱의 '해상 가능성' 계산기 (CG608).

WHY (2026-12-01 실측)
  사전문턱은 Δ ≥ +0.1%p & t ≥ 2 인데, 세션당 짝 Δ 의 실측 표준편차는 h1 2.0~3.1%p ·
  h5(비중첩) 5.8~6.6%p 다. 두 표본 t 검정의 필요 표본수는 n ≈ (2·sd/Δ)² 이므로
  +0.1%p 를 t=2 로 잡으려면 수천~수만 독립세션이 필요하다 — 보유 세션은 45~640 이다.
  즉 '문턱 미달'이 23사이클 반복된 것은 실력 문제 이전에 **측정 설계 문제**다.
  문턱을 낮추라는 뜻이 아니라, 문턱과 효과크기(그리고 표본 확보 계획)를 함께 정하라는 근거다.

사용
  python3 scripts/gate_power_calc.py                       # 기본 예시 표
  python3 scripts/gate_power_calc.py --sd 2.7 --n 225 --deltas 0.1,0.3,0.5,1.0
  python3 scripts/gate_power_calc.py --json services/xgboost-ml/reports/overnight/cg607_model_vs_rand_h1.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys


def need_n(sd: float, delta: float, t: float = 2.0) -> float:
    """두 표본 t 근사: n ≈ (t·sd/Δ)² (짝 비교 세션 수)."""
    if delta <= 0 or sd <= 0:
        return float("inf")
    return (t * sd / delta) ** 2


def detectable(sd: float, n: int, t: float = 2.0) -> float:
    """보유 n 세션에서 t=2 로 검출 가능한 최소 Δ."""
    if n <= 0:
        return float("inf")
    return t * sd / math.sqrt(n)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="돈 게이트 문턱 해상 가능성 계산기")
    ap.add_argument("--sd", type=float, default=None, help="세션당 짝 Δ 표준편차(%p)")
    ap.add_argument("--n", type=int, default=None, help="보유 독립세션 수")
    ap.add_argument("--t", type=float, default=2.0)
    ap.add_argument("--deltas", default="0.1,0.3,0.5,1.0,2.0")
    ap.add_argument("--json", default=None,
                    help="fillable_topk_expectancy 요약 JSON — fillable k별 sd·n 을 읽어 표로 출력")
    a = ap.parse_args(argv)

    if a.json:
        d = json.load(open(a.json))
        blk = d.get("conditions", {}).get("fillable", {})
        rows = []
        for k, e in (blk.get("k") or {}).items():
            p = e.get("paired") or {}
            if p.get("sd") and p.get("n_dates"):
                rows.append((k, float(p["sd"]), int(p["n_dates"])))
        if not rows:
            print(f"[FAIL] {a.json} 에 짝 sd/n 이 없다", file=sys.stderr)
            return 2
        print(f"{a.json}")
        for k, sd, n in rows:
            print(f"  k={k}: sd={sd}%p · 보유 {n}세션 → +0.1%p 필요 {need_n(sd, 0.1, a.t):,.0f}세션 "
                  f"(×{need_n(sd, 0.1, a.t) / n:.0f}) · 검출가능 최소 Δ {detectable(sd, n, a.t):.2f}%p")
        return 0

    deltas = [float(x) for x in str(a.deltas).split(",") if x.strip()]
    cases = []
    if a.sd and a.n:
        cases = [(f"sd={a.sd} n={a.n}", a.sd, a.n)]
    else:
        cases = [("h1 same_day (sd 2.7 · 225세션)", 2.7, 225),
                 ("h5 비중첩 (sd 6.2 · 45세션)", 6.2, 45),
                 ("h5 전체 stride1 (sd 6.2 · 293세션)", 6.2, 293)]
    for label, sd, n in cases:
        print(label)
        for dl in deltas:
            print(f"  Δ{dl:>4.1f}%p → 필요 {need_n(sd, dl, a.t):>9,.0f}세션 "
                  f"({'가능' if need_n(sd, dl, a.t) <= n else '불가'})")
        print(f"  보유 {n}세션에서 검출 가능한 최소 Δ = {detectable(sd, n, a.t):.2f}%p")
    return 0


if __name__ == "__main__":
    sys.exit(main())
