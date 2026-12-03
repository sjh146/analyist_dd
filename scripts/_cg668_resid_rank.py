#!/usr/bin/env python3
"""CG668 — 점수에서 '정적 종목 정체성(id)'을 빼면 전방 돈이 오르는가.

배경(실측): CG592 는 배포 arm 날짜별 AUC 의 91% 가 정적 종목 정체성(그 종목의 과거 점수
평균)이고 시점간 잔차는 +0.0101(t1.4, 유의하지 않음)라고 분해했다. 그런데 그 분해는 **AUC**
였고, 이 역할의 최우선 규칙은 돈 지표다. 여기서는 같은 id 성분을 **랭킹에서 제거**했을 때
체결가능 top-k 순기대가 개선되는지/악화되는지 짝으로 잰다.

누수 방지: id = 그 날짜 **이전** 날짜들의 점수 expanding 평균(>=5일), 폴드별로 리셋.
산출: 같은 행 집합의 두 덤프(exp=CG668_resid / CG668_full) — fillable_topk_expectancy 로 짝 비교.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--src-exp", default=None, help="입력 덤프에서 쓸 exp 태그(기본: 전체)")
    ap.add_argument("--out-prefix", required=True)
    ap.add_argument("--warmup", type=int, default=20)
    ap.add_argument("--min-history", type=int, default=5)
    a = ap.parse_args()

    buckets = defaultdict(lambda: defaultdict(list))  # fold -> date -> rows
    with open(a.inp, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if a.src_exp and r.get("exp") != a.src_exp:
                continue
            if r.get("y_pred") is None or r.get("fwd_ret") is None:
                continue
            buckets[int(r.get("fold") or 0)][str(r["date"])].append(r)

    n_out = 0
    n_dates = 0
    with open(a.out_prefix + "_resid.jsonl", "w", encoding="utf-8") as fr, \
            open(a.out_prefix + "_full.jsonl", "w", encoding="utf-8") as ff:
        for fold in sorted(buckets):
            dates = sorted(buckets[fold])
            hist = defaultdict(list)
            for di, dt in enumerate(dates):
                rows = buckets[fold][dt]
                ok = di >= a.warmup
                mids = {}
                for r in rows:
                    h = hist[str(r["code"]).zfill(6)]
                    if len(h) >= a.min_history:
                        mids[str(r["code"]).zfill(6)] = sum(h) / len(h)
                    else:
                        ok = False
                if ok and len(mids) >= 5:
                    n_dates += 1
                    for r in rows:
                        code = str(r["code"]).zfill(6)
                        base = {"fold": fold, "date": dt, "code": code,
                                "y_true": r.get("y_true"), "fwd_ret": float(r["fwd_ret"])}
                        fr.write(json.dumps({**base, "exp": "CG668_resid",
                                             "y_pred": float(r["y_pred"]) - mids[code]}) + "\n")
                        ff.write(json.dumps({**base, "exp": "CG668_full",
                                             "y_pred": float(r["y_pred"])}) + "\n")
                        n_out += 1
                for r in rows:
                    hist[str(r["code"]).zfill(6)].append(float(r["y_pred"]))
    print(json.dumps({"rows": n_out, "sessions": n_dates, "folds": len(buckets),
                      "warmup": a.warmup, "min_history": a.min_history}, ensure_ascii=False))


if __name__ == "__main__":
    main()
