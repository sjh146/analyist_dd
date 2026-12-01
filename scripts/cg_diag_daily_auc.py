"""진단: 폴드 AUC 가 '날짜 내(횡단면) 능력'인가 '날짜 간(시장) 효과'인가.

배경: 전방 성적표에서 pooled AUC 0.5466 vs daily 평균 0.5058 처럼 두 값이 크게 갈린다
(scripts/forward_scorecard.py). 스윕 원장의 폴드 AUC 도 같은 방식(pooled)이면
'모델 AUC 개선'이 실제로는 그날 시장 방향을 맞힌 것이고 횡단면 선별 능력은 0 일 수 있다.

측정(읽기 전용, 재학습 없음): 예측 덤프(jsonl: exp·fold·date·code·y_true·y_pred)에서
  A) pooled AUC  = 폴드 전체 행을 한 번에 채점 (현재 원장과 같은 방식)
  B) daily AUC   = 날짜별 AUC 의 평균 (그날 종목 간 순위 능력)
  C) 짝 Δ        = exp − ref 를 A·B 두 공간에서 각각 계산 → 부호가 유지되는가

사용:
  python3 scripts/cg_diag_daily_auc.py --preds reports/overnight/cg614_preds.jsonl \
      --ref LS_quant_q30_h5 --out reports/overnight/cg_diag_daily_auc.json
"""
from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict

import numpy as np


def auc(y: np.ndarray, p: np.ndarray) -> float | None:
    """Mann-Whitney AUC(동순위 평균). 두 클래스가 모두 있어야 한다."""
    n1 = int((y == 1).sum())
    n0 = int((y == 0).sum())
    if n1 == 0 or n0 == 0:
        return None
    order = np.argsort(p, kind="mergesort")
    ranks = np.empty(len(p), dtype=float)
    ranks[order] = np.arange(1, len(p) + 1, dtype=float)
    sp = p[order]
    i = 0
    while i < len(sp):
        j = i
        while j + 1 < len(sp) and sp[j + 1] == sp[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = (i + j + 2) / 2.0
        i = j + 1
    return float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--preds", nargs="+", required=True)
    ap.add_argument("--ref", default=None, help="짝 Δ 기준 arm 이름")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    rows: dict[str, dict[int, dict[str, list]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: [[], []])))
    for path in args.preds:
        with open(path) as fh:
            for line in fh:
                if not line.strip():
                    continue
                r = json.loads(line)
                exp = r.get("exp") or r.get("arm") or r.get("tag")
                fold = int(r.get("fold", 0) or 0)
                d = str(r.get("date"))
                y = r.get("y_true")
                p = r.get("y_pred")
                if exp is None or y is None or p is None:
                    continue
                bucket = rows[exp][fold][d]
                bucket[0].append(float(y))
                bucket[1].append(float(p))

    out: dict = {"preds": args.preds, "ref": args.ref, "arms": {}}
    daily_by_arm: dict[str, dict[str, list[float]]] = {}
    pooled_fold_by_arm: dict[str, dict[int, float]] = {}

    for exp, folds in rows.items():
        pooled_folds: dict[int, float] = {}
        daily_all: dict[str, float] = {}
        fold_daily_means: dict[int, float] = {}
        for fold, per_date in folds.items():
            Y, P = [], []
            dd: list[float] = []
            for d, (y, p) in per_date.items():
                y = np.asarray(y)
                p = np.asarray(p)
                Y.append(y)
                P.append(p)
                a = auc(y, p)
                if a is not None:
                    dd.append(a)
                    daily_all[f"{fold}|{d}"] = a
            if Y:
                Yc = np.concatenate(Y)
                Pc = np.concatenate(P)
                pa = auc(Yc, Pc)
                if pa is not None:
                    pooled_folds[fold] = pa
            if dd:
                fold_daily_means[fold] = float(np.mean(dd))
        pooled_fold_by_arm[exp] = pooled_folds
        daily_by_arm[exp] = daily_all
        pf = list(pooled_folds.values())
        dv = list(daily_all.values())
        out["arms"][exp] = {
            "n_dates": len(dv),
            "pooled_fold_mean": round(float(np.mean(pf)), 4) if pf else None,
            "pooled_fold_std": round(float(np.std(pf)), 4) if pf else None,
            "pooled_folds": {str(k): round(v, 4) for k, v in sorted(pooled_folds.items())},
            "daily_mean": round(float(np.mean(dv)), 4) if dv else None,
            "daily_std": round(float(np.std(dv)), 4) if dv else None,
            "daily_median": round(float(np.median(dv)), 4) if dv else None,
            "daily_frac_gt_050": round(float(np.mean([v > 0.5 for v in dv])), 4) if dv else None,
            "fold_daily_means": {str(k): round(v, 4) for k, v in sorted(fold_daily_means.items())},
        }

    if args.ref and args.ref in out["arms"]:
        for exp in out["arms"]:
            if exp == args.ref:
                continue
            pf = pooled_fold_by_arm.get(exp, {})
            pr = pooled_fold_by_arm.get(args.ref, {})
            common = sorted(set(pf) & set(pr))
            dp = [pf[f] - pr[f] for f in common]
            dd = []
            for key, v in daily_by_arm.get(exp, {}).items():
                if key in daily_by_arm.get(args.ref, {}):
                    dd.append(v - daily_by_arm[args.ref][key])
            out["arms"][exp]["delta_vs_ref"] = {
                "ref": args.ref,
                "pooled_fold_delta_mean": round(float(np.mean(dp)), 4) if dp else None,
                "pooled_fold_delta_pos": f"{sum(1 for x in dp if x > 0)}/{len(dp)}" if dp else None,
                "daily_delta_mean": round(float(np.mean(dd)), 4) if dd else None,
                "daily_delta_pos_dates": f"{sum(1 for x in dd if x > 0)}/{len(dd)}" if dd else None,
            }

    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
