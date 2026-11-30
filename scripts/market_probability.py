"""시장 방향 확률(코스닥·코스피) — 특징 3개만 쓰는 소형 모델.

WHY(2026-11-30 실측): 14~18개 특징을 넣은 모델은 AUC 0.50~0.52 로 정보가 없었다.
반면 **미장 야간(NASDAQ) 단일 특징**은 다음날 종가 방향 AUC 0.603, 개장 갭 방향 일치
|NASDAQ|≥1% 에서 86.7% 였다. 표본이 241일뿐이므로 특징을 늘리면 과적합된다.
그래서 us_ret · us_vix_chg · 자기 지수 전일수익 3개만 쓴다.

출력: data/state/market_probability.json (피드·트레이더가 노출 조절에 사용)

사용:
    python3 scripts/market_probability.py
"""
from __future__ import annotations

import json
import os
from datetime import datetime

import numpy as np
import pandas as pd
import psycopg2

OUT = "/home/jhshi/analyist_dd/data/state/market_probability.json"
PRED_LEDGER = "/home/jhshi/analyist_dd/data/reports/market_prob_predictions.jsonl"
FEATURES = ["us_ret"]


def load_env(path: str = "/home/jhshi/analyist_dd/.env") -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def us_frame() -> pd.DataFrame:
    frames = {}
    for series, col in (("NASDAQCOM", "us"), ("VIXCLS", "vix")):
        path = f"/home/jhshi/analyist_dd/data/cache/fred_{series}.csv"
        d = pd.read_csv(path)
        d.columns = ["date", col]
        d["date"] = pd.to_datetime(d["date"])
        d[col] = pd.to_numeric(d[col], errors="coerce")
        frames[series] = d.dropna()
    # 휴장일(NaN)은 버린 뒤 실제 거래 세션 연속으로 수익률을 계산한다.
    # NaN 을 남긴 채 pct_change 하면 휴장 다음날이 통째로 NaN 이 되어 최신 세션이 사라진다.
    nas = frames["NASDAQCOM"][["date", "us"]].dropna().copy()
    nas["us_ret"] = nas["us"].pct_change()
    vix = frames["VIXCLS"][["date", "vix"]].dropna().copy()
    vix["us_vix_chg"] = vix["vix"].pct_change()
    us = nas.merge(vix, on="date", how="left").sort_values("date")
    us["vix"] = us["vix"].ffill()
    return us[["date", "us_ret", "us_vix_chg"]].dropna(subset=["us_ret"])


def fit(X: np.ndarray, y: np.ndarray, l2: float = 1.0) -> np.ndarray:
    Xb = np.hstack([np.ones((len(X), 1)), X])
    w = np.zeros(Xb.shape[1])
    for _ in range(300):
        p = 1 / (1 + np.exp(-np.clip(Xb @ w, -30, 30)))
        H = (Xb * (p * (1 - p))[:, None]).T @ Xb + l2 * np.diag(np.append([0.0], np.ones(len(w) - 1)))
        grad = Xb.T @ (p - y) + l2 * np.concatenate([[0.0], w[1:]])
        step = np.linalg.solve(H, grad)
        w -= step
        if np.max(np.abs(step)) < 1e-7:
            break
    return w


def predict(w: np.ndarray, x: np.ndarray) -> float:
    z = float(w[0] + x @ w[1:])
    return 1 / (1 + np.exp(-np.clip(z, -30, 30)))


def auc_score(y: np.ndarray, p: np.ndarray) -> float:
    pos, neg = (y == 1).sum(), (y == 0).sum()
    if pos == 0 or neg == 0:
        return float("nan")
    order = np.argsort(p)
    ranks = np.empty_like(order, float)
    ranks[order] = np.arange(1, len(p) + 1)
    return float((ranks[y == 1].sum() - pos * (pos + 1) / 2) / (pos * neg))


def main() -> int:
    load_env()
    us = us_frame()
    conn = psycopg2.connect(host="127.0.0.1", port=5434,
                            dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
                            user=os.environ.get("POSTGRES_USER", "stock_user"),
                            password=os.environ.get("POSTGRES_PASSWORD", ""))
    idx = pd.read_sql("select index_code, trade_date, open, close from index_daily "
                      "where index_code in ('KOSPI','KOSDAQ') order by trade_date", conn)
    conn.close()
    idx["trade_date"] = pd.to_datetime(idx["trade_date"])

    out = {"generated_at": datetime.now().astimezone().isoformat(), "model": "logistic_3f",
           "features": FEATURES, "index": {}}
    for code in ("KOSDAQ", "KOSPI"):
        d = idx[idx["index_code"] == code].sort_values("trade_date").copy()
        d["ret"] = d["close"].pct_change()
        d["gap"] = d["open"] / d["close"].shift(1) - 1
        d = pd.merge_asof(d, us.sort_values("date"), left_on="trade_date", right_on="date",
                          direction="backward", allow_exact_matches=False)
        d["ret_lag1"] = d["ret"].shift(1)
        # us_ret 은 이미 '그 한국일 직전 미국 세션'으로 정렬돼 있다(merge_asof backward).
        # 따라서 같은 행의 지수 수익률이 곧 예측 대상이다 — shift(-1) 을 쓰면 하루 어긋난다.
        d["y"] = (d["ret"] > 0).astype(int)
        d["fwd"] = d["ret"]
        d = d.dropna(subset=FEATURES + ["fwd"]).reset_index(drop=True)

        X, y = d[FEATURES].to_numpy(float), d["y"].to_numpy(float)
        mu, sd = X[:200].mean(0), X[:200].std(0)
        sd[sd == 0] = 1.0
        preds, truth = [], []
        for i in range(200, len(d) - 1):
            m2, s2 = X[:i].mean(0), X[:i].std(0)
            s2[s2 == 0] = 1.0
            w = fit((X[:i] - m2) / s2, y[:i])
            preds.append(predict(w, (X[i] - m2) / s2))
            truth.append(int(y[i]))
        preds, truth = np.array(preds), np.array(truth)
        acc = float(((preds >= 0.5).astype(int) == truth).mean())

        # 오늘(마지막 행) 확률 — 전체 데이터로 적합
        m2, s2 = X.mean(0), X.std(0)
        s2[s2 == 0] = 1.0
        w = fit((X - m2) / s2, y)
        us_last = float(us["us_ret"].iloc[-1])
        us_date = str(us["date"].iloc[-1].date())
        p_today = predict(w, (np.array([us_last], float) - m2) / s2)

        # 갭 회귀(단일 특징) — 익일 시가 갭 기대값
        gx = d["us_ret"].to_numpy(float)
        gy = d["gap"].to_numpy(float)
        beta, alpha = np.polyfit(gx, gy, 1)
        gap_est = alpha + beta * us_last
        dir_match = float(((gx > 0) == (gy > 0)).mean())

        asof_d = d["trade_date"].iloc[-1]
        target = asof_d + pd.Timedelta(days=1)
        while target.weekday() >= 5:
            target += pd.Timedelta(days=1)
        out["index"][code] = {
            "target_date": str(target.date()),
            "p_up": round(float(p_today), 4),
            "auc_oos": round(float(auc_score(truth, preds)), 4),
            "acc_oos": round(acc, 4),
            "n_oos": int(len(preds)),
            "gap_est_pct": round(float(gap_est) * 100, 3),
            "gap_dir_match": round(dir_match, 4),
            "asof": str(asof_d.date()),
            "us_ret": round(us_last * 100, 3),
            "us_date": us_date,
        }
        print(f"{code}: 다음 거래일 p_up {p_today:.1%} · OOS AUC {out['index'][code]['auc_oos']} "
              f"(n {len(preds)}) · 갭예상 {gap_est*100:+.2f}% · 미장 {us_date} {us_last*100:+.2f}%")

    os.makedirs(os.path.dirname(PRED_LEDGER), exist_ok=True)
    with open(PRED_LEDGER, "a", encoding="utf-8") as fh:
        for code, row in out["index"].items():
            fh.write(json.dumps({"generated_at": out["generated_at"], "code": code, **row},
                                ensure_ascii=False) + "\n")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(f"저장: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
