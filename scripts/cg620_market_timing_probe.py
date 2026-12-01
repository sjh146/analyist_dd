"""CG620 후보 진단 v2: 시장레벨 피처를 '지수·테마 방향' 예측에 쓴다 (시간정합 수리판).

v1 버그(2026-12-01 17:4x 자체 발견): 인덱스 데이터셋을 (code, date) 순으로 쌓아
확장창 폴드가 **날짜를 가로질러** 잘렸다 → fold4·5 의 테스트(KOSDAQ 2025년 구간)가
학습(KOSPI 같은 날짜)에 이미 들어가 있었다(같은 날 시장레벨 피처 = 그날 방향 정보).
수리: ① 행을 전역 날짜순 정렬 ② 폴드 경계를 '날짜' 단위로 자른다 ③ 결측 대체를
폴드 학습구간 중앙값으로만 수행(전체 표본 중앙값 금지) ④ 라벨 순열 널(같은 파이프라인,
라벨만 교란)을 함께 계산해 AUC 0.63 이 파이프라인 인공물인지 확인.

사전 등록(변경 금지): 지수 다음날 방향 확장창 5폴드 평균 AUC ≥ 0.60 & 폴드 4/5 > 0.55 → 신호.
테마도 같은 문턱. 둘 다 < 0.55 → 축 종결. 0.55~0.60 = 약신호(기록만).

사용:
  docker exec -e PGPW=... stock_xgboost_ml sh -c 'cd /app && python -u scripts/cg620_market_timing_probe.py \
      --out reports/overnight/cg620_market_timing_v2.json'
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date

import numpy as np
import psycopg2

FOLDS = 5
TRAIN_FRAC = 0.60


def auc(y: np.ndarray, p: np.ndarray) -> float | None:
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


def fetch(pw: str) -> dict:
    conn = psycopg2.connect(host="postgres", port=5432, dbname="stock_trading",
                            user="stock_user", password=pw)
    cur = conn.cursor()
    out = {}
    cur.execute("select index_code, trade_date, open, high, low, close, volume from index_daily order by trade_date, index_code")
    out["index"] = [(r[0], r[1], float(r[2]), float(r[3]), float(r[4]), float(r[5]), float(r[6] or 0)) for r in cur.fetchall()]
    cur.execute("select theme, trade_date, members, avg_ret_pct, up_ratio, trading_value from theme_index_daily order by trade_date, theme")
    out["theme"] = [(r[0], r[1], float(r[2] or 0), float(r[3] or 0), float(r[4] or 0), float(r[5] or 0)) for r in cur.fetchall()]
    cur.execute("""select trade_date, fx_usd_krw, fx_change_1m, fx_change_3m, oil_wti, oil_change_1m,
                          yield_spread, interest_rate, cpi_yoy, ppi_yoy, economic_event_count_7d,
                          economic_event_impact
                   from macro_features order by trade_date""")
    out["macro"] = cur.fetchall()
    cur.execute("""select trade_date, avg(krx_advance_decline_ratio), avg(market_breadth),
                          avg(krx_total_trading_value)
                   from supply_market_features
                   where krx_advance_decline_ratio is not null
                   group by trade_date order by trade_date""")
    out["breadth"] = cur.fetchall()
    conn.close()
    return out


def date_folds(dates: list[str]) -> list[tuple[np.ndarray, np.ndarray]]:
    """폴드 경계를 날짜 단위로 자른다(같은 날짜의 모든 행은 같은 폴드)."""
    ud = sorted(set(dates))
    start = int(len(ud) * TRAIN_FRAC)
    edges = np.linspace(start, len(ud), FOLDS + 1).astype(int)
    arr = np.asarray(dates)
    out = []
    for i in range(FOLDS):
        tr_dates = set(ud[:edges[i]])
        te_dates = set(ud[edges[i]:edges[i + 1]])
        tr = np.where(np.isin(arr, list(tr_dates)))[0]
        te = np.where(np.isin(arr, list(te_dates)))[0]
        if len(tr) and len(te):
            out.append((tr, te))
    return out


def run_model(X: np.ndarray, y: np.ndarray, dates: list[str], tag: str,
              shuffle_labels: bool = False, rng_seed: int = 7) -> dict:
    import xgboost as xgb

    yy = y.copy()
    if shuffle_labels:
        rng = np.random.default_rng(rng_seed)
        yy = rng.permutation(yy)

    res = {"tag": tag, "n": int(len(yy)), "base_rate": round(float(yy.mean()), 4),
           "n_dates": len(set(dates)), "folds": []}
    fold_aucs, pooled = [], []
    for i, (tr, te) in enumerate(date_folds(dates)):
        Xtr, Xte = X[tr].copy(), X[te].copy()
        for j in range(Xtr.shape[1]):
            c = Xtr[:, j]
            med = np.nanmedian(c)
            if np.isnan(med):
                med = 0.0
            Xtr[np.isnan(Xtr[:, j]), j] = med
            Xte[np.isnan(Xte[:, j]), j] = med
        dtr = xgb.DMatrix(Xtr, label=yy[tr])
        dte = xgb.DMatrix(Xte, label=yy[te])
        params = {"objective": "binary:logistic", "max_depth": 3, "eta": 0.05,
                  "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 5,
                  "nthread": 2, "seed": 42 + i, "eval_metric": "auc"}
        bst = xgb.train(params, dtr, num_boost_round=150, verbose_eval=False)
        p = bst.predict(dte)
        a = auc(yy[te], p)
        per_date = {}
        for d, yv, pv in zip([dates[k] for k in te], yy[te], p):
            per_date.setdefault(d, [[], []])
            per_date[d][0].append(float(yv))
            per_date[d][1].append(float(pv))
        dd = [auc(np.asarray(v[0]), np.asarray(v[1])) for v in per_date.values() if len(v[0]) >= 5]
        dd = [v for v in dd if v is not None]
        fold_aucs.append(a)
        pooled.append((yy[te], p))
        res["folds"].append({
            "fold": i + 1, "n_train": int(len(tr)), "n_test": int(len(te)),
            "auc": round(a, 4) if a is not None else None,
            "daily_auc_mean": round(float(np.mean(dd)), 4) if dd else None,
            "n_test_dates": len(per_date),
        })
    Y = np.concatenate([a for a, _ in pooled])
    P = np.concatenate([b for _, b in pooled])
    va = [f["auc"] for f in res["folds"] if f["auc"] is not None]
    res["fold_auc_mean"] = round(float(np.mean(va)), 4) if va else None
    res["fold_auc_std"] = round(float(np.std(va)), 4) if va else None
    res["fold_win_gt_055"] = f"{sum(1 for v in va if v > 0.55)}/{len(va)}"
    res["pooled_oos_auc"] = round(auc(Y, P), 4) if auc(Y, P) else None
    return res


def build_index_dataset(d: dict, macro_on: bool = True, breadth_on: bool = True) -> tuple:
    idx = {}
    for code, dt, o, h, l, c, v in d["index"]:
        idx.setdefault(code, []).append((dt, o, h, l, c, v))
    macro = {r[0]: r[1:] for r in d["macro"]}
    breadth = {r[0]: r[1:] for r in d["breadth"]}
    rows, labels, dates = [], [], []
    for code in ("KOSPI", "KOSDAQ"):
        s = sorted(idx.get(code, []), key=lambda x: x[0])
        closes = np.array([x[4] for x in s], dtype=float)
        other = "KOSDAQ" if code == "KOSPI" else "KOSPI"
        oth = {x[0]: x[4] for x in sorted(idx.get(other, []), key=lambda x: x[0])}
        oth_list = [(x[0], oth.get(x[0], np.nan)) for x in s]
        for i in range(60, len(s) - 1):
            dt, o, h, l, c, v = s[i]
            feats = [closes[i] / closes[i - 1] - 1,
                     closes[i] / closes[i - 5] - 1,
                     closes[i] / closes[i - 20] - 1,
                     o / closes[i - 1] - 1,
                     (h - l) / c if c else 0.0,
                     (c - l) / (h - l) if h > l else 0.5,
                     c / np.mean(closes[i - 19:i + 1]) - 1,
                     c / np.mean(closes[i - 59:i + 1]) - 1,
                     float(np.mean(np.diff(closes[i - 4:i + 1]) > 0)),
                     np.log1p(v),
                     1.0 if code == "KOSPI" else 0.0]
            if macro_on:
                feats += list(macro.get(dt, [np.nan] * 11))[:11]
            if breadth_on:
                feats += list(breadth.get(dt, [np.nan] * 3))[:3]
            oc, op = oth_list[i][1], oth_list[i - 1][1]
            feats.append(oc / op - 1 if (i > 0 and oc == oc and op == op and op) else np.nan)
            rows.append(feats)
            labels.append(1 if closes[i + 1] > closes[i] else 0)
            dates.append(str(dt))
    X = np.asarray(rows, dtype=np.float32)
    y = np.asarray(labels, dtype=np.int8)
    order = np.argsort(np.asarray(dates), kind="mergesort")
    return X[order], y[order], [dates[k] for k in order]


def build_theme_dataset(d: dict) -> tuple:
    by_theme = {}
    for th, dt, members, avg_ret, up_ratio, tval in d["theme"]:
        by_theme.setdefault(th, []).append((dt, members, avg_ret, up_ratio, tval))
    macro = {r[0]: r[1:] for r in d["macro"]}
    breadth = {r[0]: r[1:] for r in d["breadth"]}
    rows, labels, dates = [], [], []
    for th, s in by_theme.items():
        s = sorted(s, key=lambda x: x[0])
        rets = np.array([x[2] for x in s], dtype=float)
        upr = np.array([x[3] for x in s], dtype=float)
        tv = np.array([x[4] for x in s], dtype=float)
        mem = np.array([x[1] for x in s], dtype=float)
        for i in range(20, len(s) - 1):
            dt = s[i][0]
            feats = [rets[i], float(np.sum(rets[i - 4:i + 1])), float(np.sum(rets[i - 19:i + 1])),
                     upr[i], upr[i] - upr[i - 1], float(np.log1p(max(tv[i], 0))),
                     float(np.log1p(max(tv[i], 1)) - np.log1p(max(tv[i - 5], 1))) if tv[i - 5] > 0 else 0.0,
                     mem[i] / max(mem[i - 20], 1) - 1, float(np.mean(rets[i - 4:i + 1] > 0))]
            feats += list(macro.get(dt, [np.nan] * 11))[:11]
            feats += list(breadth.get(dt, [np.nan] * 3))[:3]
            rows.append(feats)
            labels.append(1 if rets[i + 1] > 0 else 0)
            dates.append(str(dt))
    X = np.asarray(rows, dtype=np.float32)
    y = np.asarray(labels, dtype=np.int8)
    order = np.argsort(np.asarray(dates), kind="mergesort")
    return X[order], y[order], [dates[k] for k in order]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="reports/overnight/cg620_market_timing_v2.json")
    ap.add_argument("--pgpw", default=os.environ.get("PGPW", ""))
    args = ap.parse_args()
    d = fetch(args.pgpw)

    out = {"generated": date.today().isoformat(),
           "prereg": {"index": "5폴드(날짜단위 확장창) 평균 AUC ≥0.60 & 4/5 폴드 >0.55",
                      "theme": "동일 문턱",
                      "null": "라벨 순열 시 AUC ≈0.5 여야 파이프라인 누수 없음"}}
    Xi, yi, di = build_index_dataset(d, macro_on=True, breadth_on=True)
    out["index_full"] = run_model(Xi, yi, di, "index_full")
    out["index_full_null"] = run_model(Xi, yi, di, "index_full_label_shuffled", shuffle_labels=True)
    Xi2, yi2, di2 = build_index_dataset(d, macro_on=False, breadth_on=False)
    out["index_tech_only"] = run_model(Xi2, yi2, di2, "index_tech_only")
    out["index_tech_only_null"] = run_model(Xi2, yi2, di2, "index_tech_only_shuffled", shuffle_labels=True)
    Xt, yt, dt_ = build_theme_dataset(d)
    out["theme"] = run_model(Xt, yt, dt_, "theme20_direction")
    out["theme_null"] = run_model(Xt, yt, dt_, "theme20_shuffled", shuffle_labels=True)

    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=2)
    brief = {k: {"n": v.get("n"), "dates": v.get("n_dates"), "mean": v.get("fold_auc_mean"),
                 "std": v.get("fold_auc_std"), "win": v.get("fold_win_gt_055"),
                 "pooled": v.get("pooled_oos_auc"),
                 "folds": [f["auc"] for f in v.get("folds", [])]}
             for k, v in out.items() if isinstance(v, dict) and "folds" in v}
    print(json.dumps(brief, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
