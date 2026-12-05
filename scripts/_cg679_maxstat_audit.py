#!/usr/bin/env python3
"""CG679 — 북극성 판정을 절대 최대값이 아니라 '같은 런 짝 Δ'로 다시 계산한다(읽기 전용).

질문 2개:
  Q1. 스코어보드 헤드라인 best_robust(0.5519)는 통계적으로 개선인가, 아니면 52-arm 최대통계량인가?
  Q2. 25사이클 '무개선'은 패널 혼합 탓인가? — 같은 런 안에서 기준선 arm 과 후보 arm 을 **짝지어**
      Δ 를 계산하면(패널·시드·폴드가 공통이라 패널효과 상쇄) 문턱 +0.02 를 넘는 조합이 있는가?

방법: 스코어보드와 같은 비교가능성 필터를 재사용해 원장(ME_LEDGER)의 arm 행을 모으고,
      런(=원장 record 1건) 단위로 같은 exp/config 안의 arm 쌍을 짝지어 Δ 를 센다.
출력: data/reports/cg679_maxstat_audit.json
"""
import json
import math
import os
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quant_scoreboard as Q  # noqa: E402

OUT = "data/reports/cg679_maxstat_audit.json"
BASE_ARM_HINT = "LS_quant_q30_h5"   # 등록 기준선 arm 태그


def run_arms(rec):
    """한 런(원장 1건)의 arm 행들 — 스코어보드와 동일 추출기."""
    parsed = rec.get("parsed") if isinstance(rec.get("parsed"), dict) else {}
    cfg = parsed.get("config")
    panel = "?"
    if isinstance(cfg, dict) and cfg.get("panel"):
        panel = str(cfg["panel"]).rsplit("/", 1)[-1]
    out = []
    for arm, val, ok, why in Q._rec_arm_entries(rec):
        if not isinstance(val, dict) or val.get("mean") is None:
            continue
        out.append({"arm": arm, "mean": float(val["mean"]),
                    "std": val.get("std"), "n_folds": val.get("n_folds"),
                    "panel": panel, "comparable": ok})
    return out


def main():
    recs = Q._jsonl(Q.ME_LEDGER)
    base = float(Q.BASELINE_ROBUST)
    thr = base + float(Q.SIGNAL_DELTA)

    rows, paired = [], []
    for rec in recs:
        arms = run_arms(rec)
        rows += [dict(a, id=rec.get("id"), ts=rec.get("ts"),
                      verdict=str(rec.get("verdict") or "")[:100]) for a in arms]
        if len(arms) < 2:
            continue
        ctl = [a for a in arms if a["arm"] == BASE_ARM_HINT]
        if not ctl:
            # 기준선 arm 이 없으면 그 런의 최저 arm 을 대조로 쓰지 않는다(임의 대조 금지)
            continue
        c0 = ctl[0]
        for a in arms:
            if a["arm"] == BASE_ARM_HINT:
                continue
            paired.append({"id": rec.get("id"), "ts": rec.get("ts"), "panel": a["panel"],
                           "arm": a["arm"], "control": BASE_ARM_HINT,
                           "arm_mean": round(a["mean"], 4), "ctl_mean": round(c0["mean"], 4),
                           "delta": round(a["mean"] - c0["mean"], 4),
                           "verdict": str(rec.get("verdict") or "")[:80]})

    cmp_rows = sorted([r for r in rows if r["comparable"] is True], key=lambda r: -r["mean"])
    over = [r for r in cmp_rows if r["mean"] >= thr]
    n = len(cmp_rows)

    # 폴드 SE: n_folds 미기록 arm 이 많아 기본 5로 가정하고(std=폴드 std) 가정을 기록한다
    ses = []
    for r in cmp_rows:
        s = r.get("std")
        if not isinstance(s, (int, float)) or s <= 0:
            continue
        k = r["n_folds"] if isinstance(r["n_folds"], int) and r["n_folds"] > 1 else 5
        ses.append(float(s) / k ** 0.5)
    se_med = statistics.median(ses) if ses else None
    zmax = math.sqrt(2.0 * math.log(n)) if n > 1 else None
    top = cmp_rows[0] if cmp_rows else None
    top_z = ((top["mean"] - base) / (float(top["std"]) / 5 ** 0.5)) if (top and top.get("std")) else None

    paired.sort(key=lambda p: -p["delta"])
    by_arm = defaultdict(list)
    for p in paired:
        by_arm[p["arm"]].append(p)
    arm_summary = []
    for arm, lst in by_arm.items():
        ds = [p["delta"] for p in lst]
        arm_summary.append({"arm": arm, "n_runs": len(ds),
                            "median_delta": round(statistics.median(ds), 4),
                            "max_delta": round(max(ds), 4),
                            "pos_runs": sum(1 for d in ds if d > 0)})
    arm_summary.sort(key=lambda a: -a["max_delta"])

    drift = []
    by_ap = defaultdict(list)
    for r in rows:
        by_ap[r["arm"]].append(r)
    for arm, lst in by_ap.items():
        panels = {r["panel"] for r in lst}
        if len(panels) > 1:
            means = [r["mean"] for r in lst]
            drift.append({"arm": arm, "n": len(lst), "n_panels": len(panels),
                          "min": round(min(means), 4), "max": round(max(means), 4),
                          "spread": round(max(means) - min(means), 4)})
    drift.sort(key=lambda d: -d["spread"])

    res = {
        "generated_at": __import__("datetime").datetime.now().strftime("%Y-%m-%dT%H:%M:%S%z"),
        "ledger": Q.ME_LEDGER,
        "baseline_robust": base, "signal_delta": float(Q.SIGNAL_DELTA),
        "threshold": round(thr, 4),
        "n_records": len(recs), "n_arm_rows": len(rows),
        "n_comparable": n,
        "n_incomparable": sum(1 for r in rows if r["comparable"] is False),
        "n_unclassified": sum(1 for r in rows if r["comparable"] is None),
        "comparable_panels": sorted({r["panel"] for r in cmp_rows}),
        "n_over_threshold": len(over),
        "over_threshold": over[:5],
        "top5": [{k: r[k] for k in ("id", "ts", "arm", "mean", "std", "panel", "verdict")}
                 for r in cmp_rows[:5]],
        "median_mean": round(statistics.median([r["mean"] for r in cmp_rows]), 4) if cmp_rows else None,
        "se_median_assumed5": round(se_med, 4) if se_med else None,
        "zmax_expected": round(zmax, 3) if zmax else None,
        "maxstat_expected_gain": round(zmax * se_med, 4) if (zmax and se_med) else None,
        "top_z_vs_baseline": round(top_z, 2) if top_z else None,
        "paired": {
            "control_arm": BASE_ARM_HINT,
            "n_pairs": len(paired),
            "n_runs_with_control": len({p["id"] for p in paired}),
            "n_over_threshold": sum(1 for p in paired if p["delta"] >= float(Q.SIGNAL_DELTA)),
            "max": paired[0] if paired else None,
            "median_delta": round(statistics.median([p["delta"] for p in paired]), 4) if paired else None,
            "top10": paired[:10],
            "by_arm": arm_summary[:12],
        },
        "panel_drift_top": drift[:8],
        "panel_drift_median": round(statistics.median([d["spread"] for d in drift]), 4) if drift else None,
        "n_arms_multi_panel": len(drift),
        "assumptions": {
            "n_folds_default": 5,
            "note": ("n_folds 미기록 시 5로 가정(폴드 std 기준 SE). "
                     "maxstat_expected_gain = sqrt(2 ln n)·SE — 무개선이어도 최고 arm 이 그만큼 "
                     "위로 보이는 것이 정상임을 뜻한다."),
        },
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)

    print(f"Q1: 대조가능 arm {n}(전부 {res['comparable_panels']}) · 문턱 {thr:.4f} 초과 {len(over)}개")
    if top:
        print(f"    최고 {top['arm']} {top['mean']:.4f} ±{top['std']} ({top['id']}, {top['ts'][:10]}, 판정={top['verdict']})")
        print(f"    vs 기준선 z={res['top_z_vs_baseline']} · 최대통계량 기대상승 +{res['maxstat_expected_gain']} (z_max={res['zmax_expected']})")
    print(f"Q2: 같은 런 짝 Δ {len(paired)}쌍 (런 {res['paired']['n_runs_with_control']}개) · "
          f"문턱(+{float(Q.SIGNAL_DELTA)}) 초과 {res['paired']['n_over_threshold']}쌍 · 중앙 {res['paired']['median_delta']}")
    for p in paired[:5]:
        print(f"    {p['id']} {p['arm']:28s} {p['delta']:+.4f} ({p['panel']}, {p['ts'][:10]})")
    print(f"패널 이동폭: 다패널 arm {len(drift)} · 중앙 {res['panel_drift_median']}")
    print("saved", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
