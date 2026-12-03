#!/usr/bin/env python3
"""CG668-c — id(정적 종목 성분) × resid(시점 잔차) 2×2 분면별 돈.

동기: CG668-A 에서 '전체 점수' top-k 는 풀평균을 +1.07%p 이기는데, CG593(잔차 단독)·CG594(id 단독)는
각각 풀평균과 구분되지 않았다(86세션). 그렇다면 합이 각 성분보다 나은 이유는 '둘 다 높은 종목'에
있을 수 있다. 각 분면(상위/하위, 날짜별 중앙값 기준) 안에서 top-k 를 뽑아 순기대를 재면
배포 게이트로 쓸 수 있는지(동의 종목만 매수) 판정할 수 있다.

누수: id = 그 날짜 이전 점수 expanding 평균(>=5일), 폴드별 리셋, warmup 20일.
산출: 4개 jsonl(exp=CG668_q_hi_hi 등) — 같은 행집합, y_pred=분면 내 랭킹용 원점수.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out-prefix", required=True)
    ap.add_argument("--warmup", type=int, default=20)
    ap.add_argument("--min-history", type=int, default=5)
    a = ap.parse_args()

    buckets = defaultdict(lambda: defaultdict(list))
    with open(a.inp, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if r.get("y_pred") is None or r.get("fwd_ret") is None:
                continue
            buckets[int(r.get("fold") or 0)][str(r["date"])].append(r)

    files = {}
    for tag in ("hi_hi", "hi_lo", "lo_hi", "lo_lo"):
        files[tag] = open(f"{a.out_prefix}_{tag}.jsonl", "w", encoding="utf-8")
    counts = defaultdict(int)
    sessions = 0
    for fold in sorted(buckets):
        hist = defaultdict(list)
        for di, dt in enumerate(sorted(buckets[fold])):
            rows = buckets[fold][dt]
            scored = []
            for r in rows:
                code = str(r["code"]).zfill(6)
                h = hist[code]
                if len(h) >= a.min_history:
                    mid = sum(h) / len(h)
                    scored.append((float(r["y_pred"]) - mid, mid, r, code))
            if di >= a.warmup and len(scored) >= 20:
                ids = sorted(x[1] for x in scored)
                med_id = ids[len(ids) // 2]
                res = sorted(x[0] for x in scored)
                med_res = res[len(res) // 2]
                sessions += 1
                for resid, mid, r, code in scored:
                    tag = ("hi" if mid >= med_id else "lo") + "_" + ("hi" if resid >= med_res else "lo")
                    files[tag].write(json.dumps({
                        "exp": f"CG668_q_{tag}", "fold": fold, "date": dt, "code": code,
                        "y_true": r.get("y_true"), "fwd_ret": float(r["fwd_ret"]),
                        "y_pred": float(r["y_pred"])}) + "\n")
                    counts[tag] += 1
            for r in rows:
                hist[str(r["code"]).zfill(6)].append(float(r["y_pred"]))
    for f in files.values():
        f.close()
    print(json.dumps({"sessions": sessions, "counts": dict(counts)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
