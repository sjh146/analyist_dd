#!/usr/bin/env python3
"""factor_null_dump.py — 단순 팩터 '널 arm' 예측 덤프 생성기 (CG603).

WHY (2026-12-01 실측 배경)
  CG592~594 결과: 배포 arm 의 AUC 91%가 정적 종목 정체성이고, 잔차·정체성 어느 쪽도
  돈 엣지가 없다(둘 다 널 대비 t<1.7, 절대 음수). 그런데 **모델 점수 자체가 3문장짜리
  팩터(5일 반전·20일 모멘텀·20일 저변동성)보다 나은지**는 한 번도 재본 적이 없다.
  23사이클 무개선의 원인이 '조정 부족'인지 '신호 부재'인지 판정하려면 이 널 대조가 필요하다.

출력 스키마 = champion_robust_eval --dump-preds / fillable_topk_expectancy 입력
  {"exp","fold","date","code","y_true":null,"y_pred":<score>,"fwd_ret":null}
  y_true/fwd_ret 는 소비자가 DB 가격에서 재계산하므로 null 로 둔다(중복 계산 금지).

lookahead 금지: 각 팩터는 **진입일 종가까지**의 가격만 쓴다(entry=close / next_open 모두 안전).
  rev5    = -(price_t / price_{t-5} - 1)      : 5세션 반전(단기 되돌림)
  mom20   =  price_t / price_{t-20} - 1       : 20세션 모멘텀
  lowvol20= -std(일간수익률 20세션)            : 저변동성(변동성 낮을수록 높은 점수)
  rand    =  시드 고정 난수                    : 무정보 널(구조적 0 이어야 함)

사용(컨테이너 안에서)
  docker exec stock_xgboost_ml sh -c 'cd /app && python scripts/factor_null_dump.py \
      --panel /app/app/models/wf/panel_prod200_v6o_mho.npz \
      --out /app/reports/overnight/cg603_factor_po.jsonl --arms mom20,rev5,lowvol20,rand --seed 7'
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import defaultdict

import numpy as np

ARM_MIN_LAG = {"rev5": 5, "mom20": 20, "lowvol20": 21}


def build_series(codes, dates, price):
    """코드별 (날짜→인덱스) 와 종가 리스트. 패널 행 순서에 의존하지 않는다."""
    per_code = defaultdict(list)
    skip_bad = 0
    for i, (c, d, p) in enumerate(zip(codes, dates, price)):
        try:
            pv = float(p)
        except (TypeError, ValueError):
            skip_bad += 1
            continue
        if not (pv == pv) or pv <= 0:
            skip_bad += 1
            continue
        per_code[str(c).zfill(6)].append((str(d), pv, i))
    if skip_bad:
        print(f"[warn] 가격 결측/0 행 {skip_bad}개 제외", file=sys.stderr)
    out = {}
    for c, rows in per_code.items():
        rows.sort(key=lambda x: x[0])
        out[c] = {"d": [r[0] for r in rows], "p": [r[1] for r in rows],
                  "idx": [r[2] for r in rows],
                  "pos": {r[0]: k for k, r in enumerate(rows)}}
    return out


def scores_for_arm(arm, series, seed):
    """{(date, code): score} — 팩터별 전 종목 점수."""
    out = {}
    lag = ARM_MIN_LAG.get(arm, 0)
    for c, s in series.items():
        p, ds = s["p"], s["d"]
        for k in range(lag, len(p)):
            if arm == "rev5":
                base = p[k - 5]
                sc = -(p[k] / base - 1.0)
            elif arm == "mom20":
                base = p[k - 20]
                sc = p[k] / base - 1.0
            elif arm == "lowvol20":
                rets = []
                for t in range(k - 20, k):
                    p0, p1 = p[t - 1], p[t]
                    if p0 > 0:
                        rets.append(p1 / p0 - 1.0)
                if len(rets) < 10:
                    continue
                m = sum(rets) / len(rets)
                sd = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1))
                sc = -sd
            elif arm == "rand":
                sc = random.Random(f"{seed}|{ds[k]}|{c}").random()
            else:
                raise SystemExit(f"알 수 없는 arm: {arm}")
            if sc == sc and sc not in (float("inf"), float("-inf")):
                out[(ds[k], c)] = float(sc)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="단순 팩터 널 arm 덤프 생성 (CG603)")
    ap.add_argument("--panel", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--arms", default="mom20,rev5,lowvol20,rand")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args(argv)

    p = np.load(a.panel, allow_pickle=True)
    for key in ("codes", "dates", "price"):
        if key not in p:
            raise SystemExit(f"패널에 {key} 없음: {list(p.keys())}")
    series = build_series(p["codes"], p["dates"], p["price"])
    print(f"패널 {a.panel}: 종목 {len(series)} · 행 {len(p['codes'])} · "
          f"구간 {min(d for s in series.values() for d in s['d'])}~"
          f"{max(d for s in series.values() for d in s['d'])}", file=sys.stderr)

    arms = [x.strip() for x in a.arms.split(",") if x.strip()]
    written = 0
    stats = {}
    with open(a.out, "w", encoding="utf-8") as f:
        for arm in arms:
            sc = scores_for_arm(arm, series, a.seed)
            ds = sorted({d for d, _ in sc})
            stats[arm] = (len(sc), len(ds), ds[0] if ds else None, ds[-1] if ds else None)
            for (d, c) in sorted(sc):
                f.write(json.dumps({"exp": arm, "fold": 0, "date": d, "code": c,
                                    "y_true": None, "y_pred": round(sc[(d, c)], 8),
                                    "fwd_ret": None}, ensure_ascii=False) + "\n")
                written += 1
    for arm, (n, nd, d0, d1) in stats.items():
        print(f"  {arm}: {n}행 · {nd}날짜 · {d0}~{d1}", file=sys.stderr)
    print(f"[OK] {a.out} — 총 {written}행 / arm {len(arms)}개", file=sys.stderr)
    if written == 0:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
