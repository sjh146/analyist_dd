#!/usr/bin/env python3
"""CG642 — 배포 경로는 xgboost 단일만 로드한다: 앙상블을 같은 패널에서 채점하면 다중폴드 일별 AUC 가 오르는가.

WHY: 2026-12-02 라이브 로그 실측 —
  `INFO Loading existing model: /app/app/models/champion/xgboost_model.pkl`
  `INFO Model loaded from .../xgboost_model.pkl` (lightgbm/catboost 는 로드되지 않음)
  그런데 champion/robust_auc.json 은 `metric=ensemble_auc 0.5548`,
  model_aucs = {xgboost 0.5236, lightgbm 0.5663, catboost 0.5262} (2026-11-27 단일분할 val).
  즉 **등록 성능은 앙상블, 서빙은 최하위 멤버(xgb)** 다. 이 격차가 실재하는지
  같은 패널·같은 날짜·같은 라벨에서 일별 횡단면 AUC 로 직접 잰다.

측정(날짜별 횡단면 AUC, 폴드 없음 — 학습 없이 아티팩트 채점만):
  xgb_only(서빙) / lgb_only / cat_only / equal_ensemble / valauc_weighted_ensemble
  라벨: LS_quant_q30_h5 와 동일 정의(종목별 5거래일 전방수익, 날짜내 상위 30% = 1)

사용(컨테이너): python /app/scripts/_cg642_served_ensemble_probe.py
출력: /app/reports/overnight/cg642_served_ensemble.json
"""
from __future__ import annotations

import json
import pickle
from collections import defaultdict

import numpy as np

PANEL = "/app/app/models/wf/panel_200liq_short.npz"
MODEL_DIR = "/app/app/models/champion"
OUT = "/app/reports/overnight/cg642_served_ensemble.json"
MIN_CODES = 20
TOPQ = 0.70


def auc_fast(y: np.ndarray, s: np.ndarray) -> float | None:
    y = np.asarray(y, int)
    s = np.asarray(s, float)
    ok = np.isfinite(s)
    y, s = y[ok], s[ok]
    if y.sum() == 0 or (len(y) - y.sum()) == 0:
        return None
    order = np.argsort(s, kind="mergesort")
    ranks = np.empty(len(s), float)
    ranks[order] = np.arange(1, len(s) + 1)
    # tie-average
    uniq, inv, cnt = np.unique(s[order], return_inverse=True, return_counts=True)
    if (cnt > 1).any():
        csum = np.cumsum(cnt)
        start = csum - cnt
        avg = start + (cnt + 1) / 2.0
        ranks[order] = avg[inv]
    n1 = int(y.sum())
    n0 = len(y) - n1
    return float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def forward_label(dates, codes, price, horizon=5, topq=TOPQ):
    """종목별 h5 전방수익 → 날짜내 상위 (1-topq) 분위 = 1. 날짜내 최소 종목수 미달은 제외."""
    d = np.asarray(dates).astype(str)
    c = np.asarray(codes).astype(str)
    p = np.asarray(price, float)
    fwd = np.full(len(p), np.nan)
    by_code = defaultdict(list)
    for i, cc in enumerate(c):
        by_code[cc].append(i)
    for cc, ii in by_code.items():
        ii = np.asarray(ii)
        order = np.argsort(d[ii])
        ii = ii[order]
        pp = p[ii]
        f = np.full(len(ii), np.nan)
        if len(ii) > horizon:
            f[:-horizon] = pp[horizon:] / pp[:-horizon] - 1.0
        fwd[ii] = f
    y = np.full(len(p), -1, int)
    keep = np.zeros(len(p), bool)
    by_date = defaultdict(list)
    for i, dd in enumerate(d):
        by_date[dd].append(i)
    for dd, ii in by_date.items():
        ii = np.asarray(ii)
        f = fwd[ii]
        ok = np.isfinite(f)
        if ok.sum() < MIN_CODES:
            continue
        thr = np.quantile(f[ok], topq)
        yy = np.where(f >= thr, 1, 0)
        y[ii] = yy
        keep[ii] = True
    return y, keep, fwd


def main():
    p = np.load(PANEL, allow_pickle=True)
    cols = [str(x) for x in p["feature_names"]]
    X = np.asarray(p["X"], np.float32)
    dates = np.asarray(p["dates"]).astype(str)
    codes = np.asarray(p["codes"]).astype(str)
    price = np.asarray(p["price"], float)

    names = json.load(open(f"{MODEL_DIR}/feature_names.json"))
    idx = {c: i for i, c in enumerate(cols)}
    M = np.zeros((X.shape[0], len(names)), np.float32)
    missing = [f for f in names if f not in idx]
    for j, f in enumerate(names):
        if f in idx:
            M[:, j] = X[:, idx[f]]

    preds = {}
    def load(tag, fn):
        try:
            obj = pickle.load(open(f"{MODEL_DIR}/{fn}", "rb"))
            mdl = obj["model"] if isinstance(obj, dict) and "model" in obj else obj
            if tag == "xgb":
                import xgboost as xgb
                preds[tag] = np.asarray(mdl.predict(xgb.DMatrix(M)), float)
            elif tag == "lgb":
                preds[tag] = np.asarray(mdl.predict(M), float)
            else:
                preds[tag] = np.asarray(mdl.predict_proba(M)[:, 1]
                                       if hasattr(mdl, "predict_proba") else mdl.predict(M), float)
            print(f"[{tag}] ok range {preds[tag].min():.4f}~{preds[tag].max():.4f}")
        except Exception as e:  # noqa: BLE001
            print(f"[{tag}] FAIL {type(e).__name__}: {e}")

    load("xgb", "xgboost_model.pkl")
    load("lgb", "lightgbm_model.pkl")
    load("cat", "catboost_model.pkl")

    try:
        meta = json.load(open(f"{MODEL_DIR}/robust_auc.json"))
        w = meta.get("model_aucs") or {}
        w = {k: float(w.get({"xgb": "xgboost", "lgb": "lightgbm", "cat": "catboost"}[k], 0.5)) for k in ("xgb", "lgb", "cat")}
    except Exception:  # noqa: BLE001
        w = {"xgb": 0.5, "lgb": 0.5, "cat": 0.5}

    arms = dict(preds)
    avail = [k for k in ("xgb", "lgb", "cat") if k in preds]
    if len(avail) >= 2:
        arms["eq_ensemble"] = np.mean([preds[k] for k in avail], axis=0)
        tot = sum(w[k] for k in avail)
        arms["wavg_ensemble"] = sum(preds[k] * w[k] for k in avail) / (tot if tot else 1.0)

    y, keep, fwd = forward_label(dates, codes, price)

    by_date = defaultdict(list)
    for i, dd in enumerate(dates):
        by_date[dd].append(i)

    res = {}
    for tag, s in arms.items():
        per_date = []
        for dd, ii in by_date.items():
            ii = np.asarray(ii)
            m = keep[ii]
            if m.sum() < MIN_CODES:
                continue
            a = auc_fast(y[ii][m], s[ii][m])
            if a is not None:
                per_date.append(a)
        if not per_date:
            res[tag] = None
            continue
        arr = np.asarray(per_date)
        res[tag] = {
            "n_dates": int(len(arr)),
            "daily_auc_mean": round(float(arr.mean()), 4),
            "daily_auc_std": round(float(arr.std()), 4),
            "min": round(float(arr.min()), 4),
            "max": round(float(arr.max()), 4),
            "frac_dates_gt_052": round(float((arr > 0.52).mean()), 4),
        }

    # 짝 비교(같은 날짜만)
    pairs = {}
    if "xgb" in arms:
        for tag in arms:
            if tag == "xgb":
                continue
            diffs = []
            for dd, ii in by_date.items():
                ii = np.asarray(ii)
                m = keep[ii]
                if m.sum() < MIN_CODES:
                    continue
                a0 = auc_fast(y[ii][m], arms["xgb"][ii][m])
                a1 = auc_fast(y[ii][m], arms[tag][ii][m])
                if a0 is not None and a1 is not None:
                    diffs.append(a1 - a0)
            if diffs:
                d = np.asarray(diffs)
                pairs[tag] = {
                    "paired_delta_vs_xgb": round(float(d.mean()), 4),
                    "t": round(float(d.mean() / (d.std(ddof=1) / np.sqrt(len(d)))), 2) if len(d) > 2 and d.std(ddof=1) > 0 else None,
                    "win_rate": round(float((d > 0).mean()), 4),
                    "n_dates": int(len(d)),
                }

    # 기간 분해(학습 빈티지 노후화 가설): 날짜 3분할 각 구간의 xgb 일별 AUC
    period = {}
    if "xgb" in arms:
        ds = sorted(by_date)
        n = len(ds)
        thirds = [ds[: n // 3], ds[n // 3: 2 * n // 3], ds[2 * n // 3:]]
        for pi, part in enumerate(thirds, 1):
            arr = []
            for dd in part:
                ii = np.asarray(by_date[dd])
                m = keep[ii]
                if m.sum() < MIN_CODES:
                    continue
                a = auc_fast(y[ii][m], arms["xgb"][ii][m])
                if a is not None:
                    arr.append(a)
            if arr:
                arr = np.asarray(arr)
                period[f"third{pi}"] = {
                    "span": [str(part[0]), str(part[-1])],
                    "n_dates": int(len(arr)),
                    "xgb_daily_auc": round(float(arr.mean()), 4),
                }

    out = {
        "panel": PANEL,
        "n_rows": int(len(dates)),
        "n_dates_total": int(len(by_date)),
        "n_dates_scored": res.get("xgb", {}).get("n_dates") if res.get("xgb") else None,
        "champion_feature_names": len(names),
        "missing_from_panel": missing,
        "label": "h5 forward return, per-date top 30% = 1 (LS_quant_q30_h5 정의)",
        "weights_from_robust_auc": w,
        "models_available": avail,
        "arms": res,
        "paired": pairs,
        "period_xgb": period,
        "note": "일별 횡단면 AUC 평균. 학습 없음 — 아티팩트 채점만. AUC 만으로 승격 금지(스킬 최우선 규칙).",
    }
    with open(OUT, "w") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    print("OUT:", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
