#!/usr/bin/env python3
"""CG684(파일명 cg683) 판정 — 거시 블록 수리 A/B 의 같은-폴드 짝 Δ.

원본 패널 런과 ppi/cpi 수리 패널 런의 폴드별 AUC 를 짝지어 Δ 를 계산한다.
창(test_from/test_to)이 다르면 판정 무효(측정 정합성). 폴드 std·승률·짝 t 병기.
"""
import json
import statistics as st
import sys

CTL = "/app/reports/overnight/cg683_ctl_summary.json"
FIX = "/app/reports/overnight/cg683_fix_summary.json"


def load(p):
    d = json.load(open(p))
    arm = d["results"][0]
    folds = arm["folds"]
    return arm, {k: v for k, v in folds.items() if isinstance(v, dict) and isinstance(v.get("mean"), (int, float))}


def main():
    a_arm, a = load(CTL)
    b_arm, b = load(FIX)
    keys = sorted(set(a) & set(b), key=lambda x: int(x.replace("fold", "")))
    if not keys:
        print("판정불가: 공통 폴드 없음"); sys.exit(1)
    mismatch = [k for k in keys if (a[k].get("test_from"), a[k].get("test_to")) != (b[k].get("test_from"), b[k].get("test_to"))]
    deltas, actl, afix, rows = [], [], [], []
    for k in keys:
        d = b[k]["mean"] - a[k]["mean"]
        deltas.append(d); actl.append(a[k]["mean"]); afix.append(b[k]["mean"])
        rows.append({"fold": k, "window": [a[k].get("test_from"), a[k].get("test_to")],
                     "ctl": round(a[k]["mean"], 4), "fix": round(b[k]["mean"], 4), "delta": round(d, 4)})
    m = st.mean(deltas)
    sd = st.pstdev(deltas) if len(deltas) > 1 else 0.0
    se = sd / (len(deltas) ** 0.5) if len(deltas) > 1 else None
    out = {
        "item": "CG684",
        "ctl_arm": a_arm.get("exp"), "fix_arm": b_arm.get("exp"),
        "n_folds": len(keys), "window_mismatch": mismatch,
        "ctl_mean": round(st.mean(actl), 4), "fix_mean": round(st.mean(afix), 4),
        "delta_mean": round(m, 4), "delta_sd": round(sd, 4),
        "delta_se": round(se, 4) if se else None,
        "paired_t": round(m / se, 2) if se else None,
        "fold_win_rate": round(sum(1 for d in deltas if d > 0) / len(deltas), 2),
        "folds": rows,
    }
    if mismatch:
        out["verdict"] = "판정불가 — 폴드 창이 다르다(측정 정합성 위반)"
    elif len(keys) < 3:
        out["verdict"] = "판정불가 — 폴드 수 부족"
    elif m >= 0.02 and out["fold_win_rate"] >= 0.8:
        out["verdict"] = "신호 — 거시 블록 수리가 폴드 평균 +0.02 이상(승격 후보 검토, 이 루프에서 승격 금지)"
    elif abs(m) < 0.01:
        out["verdict"] = "노이즈 — 거시 블록 수리는 AUC 레버 아님(데이터 위생으로만 기록)"
    else:
        out["verdict"] = "노이즈 — 문턱(+0.02) 미달, 부호 %.4f" % m
    print(json.dumps(out, ensure_ascii=False, indent=1))
    json.dump(out, open("/app/reports/overnight/cg683_verdict.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
