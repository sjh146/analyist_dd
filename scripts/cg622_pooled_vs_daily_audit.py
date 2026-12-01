"""CG622: 판정 지표 감사 — pooled AUC Δ 와 daily(횡단면) AUC Δ 가 같은 것을 재는가.

배경
- 스코어보드·실험 판정은 지금까지 **폴드 평균 pooled AUC**(ens_pooled_auc) 로 이뤄졌다.
- 그런데 전방 성적표 실측(2026-12-01): 배포 챔피언 pooled 0.5468 vs daily 0.5064 — 두 값이
  같은 모델에서 0.04 나 벌어진다. pooled AUC 는 '날짜 간' 차이를 섞어 계산하므로, 날짜 안에서
  종목 순위를 매기는 과제(횡단면 선별)와 다른 것을 잰다.
- 과거 스윕 요약(services/xgboost-ml/reports/overnight/*_summary.json)에는 fold 별
  ens_pooled_auc 와 daily_auc_mean 이 **둘 다** 남아 있다 → 재학습 없이 회고 감사가 가능하다.

이 스크립트는 같은 런(같은 요약 파일 = 같은 패널·폴드·시드) 안의 arm 짝에 대해
Δpooled 와 Δdaily 를 각각 계산하고, ① 부호 일치율 ② 순위 상관 ③ pooled 만 보고 '문턱 통과'가
되는 arm 의 수를 센다. 읽기 전용 · CPU 거의 0(JSON 파싱만).

사용: python3 scripts/cg622_pooled_vs_daily_audit.py [--out reports/overnight/cg622_audit.json]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys

CTL_PREF = ("LS_quant_q30_h5",)


def fold_means(exp: dict) -> tuple[float | None, float | None, int]:
    """(pooled fold-mean, daily fold-mean, n_folds) — 둘 다 있는 폴드만 사용."""
    p, d = [], []
    for v in (exp.get("folds") or {}).values():
        if not isinstance(v, dict):
            continue
        a = v.get("ens_pooled_auc")
        b = v.get("daily_auc_mean")
        if a is None or b is None:
            continue
        p.append(float(a))
        d.append(float(b))
    if not p:
        return None, None, 0
    return statistics.fmean(p), statistics.fmean(d), len(p)


def spearman(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    def rank(a):
        order = sorted(range(n), key=lambda i: a[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and a[order[j + 1]] == a[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r
    rx, ry = rank(xs), rank(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return None if den == 0 else num / den


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="reports/overnight/cg622_audit.json")
    ap.add_argument("--threshold", type=float, default=0.02)
    args = ap.parse_args()

    files = sorted(glob.glob("services/xgboost-ml/reports/overnight/*summary*.json"))
    files += sorted(glob.glob("reports/overnight/*summary*.json"))

    pairs = []
    n_exp = n_daily = 0
    for f in files:
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError) as e:
            print(f"skip {f}: {e}", file=sys.stderr)
            continue
        res = d.get("results")
        if not isinstance(res, list) or not res:
            continue
        stats = {}
        for e in res:
            name = e.get("exp")
            p, dd, nf = fold_means(e)
            if p is None:
                continue
            n_exp += 1
            n_daily += 1
            stats[name] = (p, dd, nf)
        if len(stats) < 2:
            continue
        ctl = next((c for c in CTL_PREF if c in stats), None)
        if ctl is None:
            ctl = next(iter(stats))
        cp, cd, _ = stats[ctl]
        for name, (p, dd, nf) in stats.items():
            if name == ctl:
                continue
            pairs.append({
                "file": os.path.basename(f),
                "arm": name,
                "control": ctl,
                "d_pooled": round(p - cp, 4),
                "d_daily": round(dd - cd, 4),
                "n_folds": nf,
            })

    agree = sum(1 for x in pairs if (x["d_pooled"] > 0) == (x["d_daily"] > 0))
    both_signif = [x for x in pairs if abs(x["d_pooled"]) >= args.threshold]
    passed_but_flat = [x for x in both_signif
                       if x["d_pooled"] >= args.threshold and x["d_daily"] < 0.005]
    rho = spearman([x["d_pooled"] for x in pairs], [x["d_daily"] for x in pairs])

    out = {
        "n_files": len(files),
        "n_experiments_with_both_metrics": n_exp,
        "n_pairs": len(pairs),
        "sign_agreement_rate": round(agree / len(pairs), 4) if pairs else None,
        "spearman_d_pooled_vs_d_daily": None if rho is None else round(rho, 4),
        "n_pairs_abs_d_pooled_ge_threshold": len(both_signif),
        "n_pooled_pass_daily_flat": len(passed_but_flat),
        "examples_pooled_pass_daily_flat": passed_but_flat[:8],
        "median_abs_d_pooled": round(statistics.median([abs(x["d_pooled"]) for x in pairs]), 4) if pairs else None,
        "median_abs_d_daily": round(statistics.median([abs(x["d_daily"]) for x in pairs]), 4) if pairs else None,
        "pairs": pairs,
    }
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)

    print(f"pairs={len(pairs)} exps={n_exp} files={len(files)}")
    print(f"부호일치율={out['sign_agreement_rate']} spearman(Δpooled,Δdaily)={out['spearman_d_pooled_vs_d_daily']}")
    print(f"|Δpooled|≥{args.threshold}: {len(both_signif)}건 · 그중 daily Δ<+0.005: {len(passed_but_flat)}건")
    print(f"median |Δpooled|={out['median_abs_d_pooled']} · median |Δdaily|={out['median_abs_d_daily']}")
    for x in passed_but_flat[:5]:
        print(f"  pooled만 통과: {x['arm']} vs {x['control']} Δpooled={x['d_pooled']} Δdaily={x['d_daily']} ({x['file']})")
    print(f"out: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
