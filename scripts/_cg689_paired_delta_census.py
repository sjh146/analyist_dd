#!/usr/bin/env python3
"""CG689 — 원장 전체 '같은 런 짝 Δ' 인구조사 (읽기 전용).

목적: 25사이클 무개선이 '노력 부족'인지 '구조'인지 판정한다.
원장(model_engineer_ledger.jsonl)의 모든 항목에서 parsed.pairs 를 모아
짝 Δ 분포(중앙값·양(+)비율·+0.02 돌파 수)를 계산한다. 게이트·기준선은 건드리지 않는다.

사용: python3 scripts/_cg689_paired_delta_census.py [--out data/reports/cg689_paired_census.json]
"""
import json
import statistics as st
import sys
from collections import Counter

LEDGER = "data/reports/model_engineer_ledger.jsonl"
OUT = "data/reports/cg689_paired_census.json"


def main() -> int:
    out = OUT
    if "--out" in sys.argv:
        out = sys.argv[sys.argv.index("--out") + 1]

    seen = set()          # (id, arm) 중복 채점 방지 — 같은 실험이 여러 번 기록될 수 있다
    rows = []
    n_lines = 0
    rc_ids = Counter()

    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            n_lines += 1
            try:
                rec = json.loads(line)
            except Exception:
                continue
            eid = rec.get("id") or "?"
            rc_ids[(eid, rec.get("rc"))] += 1
            parsed = rec.get("parsed") or {}
            pairs = parsed.get("pairs") or {}
            if not isinstance(pairs, dict):
                continue
            arms = parsed.get("arms") or {}
            for arm, p in pairs.items():
                if not isinstance(p, dict):
                    continue
                d = p.get("deltas")
                if not isinstance(d, list) or len(d) < 2:
                    continue
                key = (eid, arm)
                if key in seen:
                    continue
                seen.add(key)
                mean = p.get("mean")
                if mean is None:
                    mean = st.mean(d)
                rows.append({
                    "id": eid,
                    "arm": arm,
                    "vs": p.get("vs"),
                    "mean": round(float(mean), 4),
                    "std": round(float(p.get("std") or st.pstdev(d)), 4),
                    "n": len(d),
                    "pos": int(p.get("pos") if p.get("pos") is not None else sum(1 for x in d if x > 0)),
                    "arm_mean": round(float((arms.get(arm) or {}).get("mean") or 0.0), 4),
                    "ctl_mean": round(float((arms.get(p.get("vs")) or {}).get("mean") or 0.0), 4),
                })

    means = [r["mean"] for r in rows]
    summary = {
        "n_ledger_lines": n_lines,
        "n_unique_paired_arms": len(rows),
        "n_distinct_experiments": len({r["id"] for r in rows}),
        "delta_mean_of_means": round(st.mean(means), 4) if means else None,
        "delta_median": round(st.median(means), 4) if means else None,
        "delta_p10": round(sorted(means)[int(0.10 * (len(means) - 1))], 4) if means else None,
        "delta_p90": round(sorted(means)[int(0.90 * (len(means) - 1))], 4) if means else None,
        "share_positive": round(sum(1 for x in means if x > 0) / len(means), 3) if means else None,
        "n_ge_plus_0_02": sum(1 for x in means if x >= 0.02),
        "n_ge_plus_0_01": sum(1 for x in means if x >= 0.01),
        "n_le_minus_0_02": sum(1 for x in means if x <= -0.02),
        "best5": sorted(rows, key=lambda r: -r["mean"])[:5],
        "worst3": sorted(rows, key=lambda r: r["mean"])[:3],
        "method": "ledger JSONL → parsed.pairs[arm].deltas (같은 런 폴드별 짝 Δ). 실험·arm 단위 중복 제거. 게이트·기준선 무변경.",
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "rows": rows}, f, ensure_ascii=False, indent=1)

    s = summary
    print(f"원장 {s['n_ledger_lines']}행 · 짝 Δ 보유 arm {s['n_unique_paired_arms']}개 "
          f"({s['n_distinct_experiments']}실험)")
    print(f"짝 Δ: 평균 {s['delta_mean_of_means']:+.4f} · 중앙 {s['delta_median']:+.4f} "
          f"· p10 {s['delta_p10']:+.4f} · p90 {s['delta_p90']:+.4f} · 양(+) {s['share_positive']:.1%}")
    print(f"≥+0.02: {s['n_ge_plus_0_02']}개 · ≥+0.01: {s['n_ge_plus_0_01']}개 · ≤−0.02: {s['n_le_minus_0_02']}개")
    for r in s["best5"]:
        print(f"  최고 {r['id']} {r['arm']} Δ{r['mean']:+.4f} (arm {r['arm_mean']:.4f} vs {r['ctl_mean']:.4f}, {r['pos']}/{r['n']})")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
