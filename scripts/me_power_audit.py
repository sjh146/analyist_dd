#!/usr/bin/env python3
"""엔지니어 원장 전수 감사: (1) 북극성 카운터에 왜 25/593 만 계상되는가
(2) 같은 런 짝 Δ 의 실제 검정력(MDE)은 얼마인가 — +0.02 문턱이 해상 가능한가.

읽기 전용. 출력: data/reports/me_power_audit_<date>.json + 콘솔 요약.
"""
import json, statistics as st, collections, datetime, os

LEDGER = "/home/jhshi/analyist_dd/data/reports/model_engineer_ledger.jsonl"
OUT = "/home/jhshi/analyist_dd/data/reports/me_power_audit_20261205.json"

recs = [json.loads(l) for l in open(LEDGER) if l.strip()]

cats = collections.Counter()
arms_all, arms_multi, pair_rows = [], [], []
per_rec = []
for r in recs:
    p = r.get("parsed") if isinstance(r.get("parsed"), dict) else {}
    arms = p.get("arms") if isinstance(p.get("arms"), dict) else {}
    usable = {k: v for k, v in arms.items()
              if isinstance(v, dict) and isinstance(v.get("folds"), list) and len(v["folds"]) >= 3
              and all(isinstance(x, (int, float)) for x in v["folds"])
              and isinstance(v.get("mean"), (int, float))}
    if not arms:
        cats["money_or_no_arm(원장 계상 불가)"] += 1
        continue
    if not usable:
        cats["arm 있으나 folds 없음"] += 1
        continue
    cats["folds 있음"] += 1
    per_rec.append((r, usable))
    for k, v in usable.items():
        fold_std = st.pstdev(v["folds"]) if len(v["folds"]) > 1 else 0.0
        arms_all.append({"id": r.get("id"), "arm": k, "mean": v["mean"],
                         "fold_std_calc": round(fold_std, 5),
                         "fold_std_rec": v.get("std"), "n_folds": len(v["folds"])})
        if len(usable) >= 2:
            arms_multi.append(k)

# 같은 런 안의 짝 Δ: 각 arm vs 같은 런의 첫 arm(대조 후보)
for r, usable in per_rec:
    if len(usable) < 2:
        continue
    names = list(usable)
    # 대조군 추정: 이름에 ctl/control/ctl 포함 우선, 없으면 첫 arm
    ctl = next((n for n in names if any(t in n.lower() for t in ("ctl", "control", "_base", "base_"))), names[0])
    base = usable[ctl]["folds"]
    for n in names:
        if n == ctl:
            continue
        d = [a - b for a, b in zip(usable[n]["folds"], base)]
        if len(d) < 3:
            continue
        m = st.mean(d)
        sd = st.pstdev(d) if len(d) > 1 else 0.0
        se = sd / (len(d) ** 0.5)
        pair_rows.append({"id": r.get("id"), "ts": r.get("ts"), "arm": n, "ctl": ctl,
                          "delta": round(m, 4), "sd_delta": round(sd, 4),
                          "se": round(se, 4), "n_folds": len(d),
                          "t": round(m / se, 2) if se > 0 else None})

fold_stds = [a["fold_std_calc"] for a in arms_all]
ses = [p["se"] for p in pair_rows if p["se"] and p["se"] > 0]
summary = {
    "n_ledger": len(recs),
    "categorization": dict(cats),
    "arms_with_folds": len(arms_all),
    "records_with_multiple_arms": sum(1 for _, u in per_rec if len(u) >= 2),
    "pairs": len(pair_rows),
    "fold_std": {"median": round(st.median(fold_stds), 4), "p90": round(sorted(fold_stds)[int(0.9 * (len(fold_stds) - 1))], 4),
                 "n": len(fold_stds)},
    "paired_se": {"median": round(st.median(ses), 4), "p25": round(sorted(ses)[int(0.25 * (len(ses) - 1))], 4),
                  "p75": round(sorted(ses)[int(0.75 * (len(ses) - 1))], 4), "n": len(ses)},
}
# MDE: 80% 검정력, 양측 α=0.05 → 약 2.8×SE. 5폴드 기준, 폴드당 Δ sd 로부터 필요 폴드수.
mde = 2.8 * summary["paired_se"]["median"] if ses else None
summary["mde_80pct_at_median_se"] = round(mde, 4) if mde else None
# 관측된 폴드당 Δ sd 중앙값으로, 0.02 검출에 필요한 폴드 수 n: 2.8*sd/sqrt(n) <= 0.02
if pair_rows:
    sd_med = st.median([p["sd_delta"] for p in pair_rows])
    n_need = (2.8 * sd_med / 0.02) ** 2
    summary["fold_delta_sd_median"] = round(sd_med, 4)
    summary["folds_needed_for_0.02"] = int(n_need) + 1
    summary["seeds_mult_x_current5"] = round(n_need / 5.0, 1)

json.dump({"summary": summary, "pairs": pair_rows[-60:], "arms": arms_all[-80:]},
          open(OUT, "w"), ensure_ascii=False, indent=1)
print(json.dumps(summary, ensure_ascii=False, indent=1))
print("OUT", OUT)
# 최근 같은 런 짝 상위 10
for p in sorted([x for x in pair_rows if x["t"] is not None], key=lambda x: -abs(x["t"]))[:10]:
    print(p["ts"], p["id"], p["arm"], "Δ%.4f sd%.4f se%.4f t%.2f n%d" % (p["delta"], p["sd_delta"], p["se"], p["t"], p["n_folds"]))
