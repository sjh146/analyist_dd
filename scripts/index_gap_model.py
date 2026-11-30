"""코스닥 개장 갭 예측 — 미장 야간(NASDAQ·VIX)이 실제로 다음날 시가를 설명하는가.

WHY(2026-11-30): 지수 방향(다음날 종가>시가 아닌 종가>전일종가)은 AUC 0.51~0.52로
정보가 거의 없었다. 그런데 '개장 갭'은 미장 야간과 기계적으로 연결된다 —
그 연결을 실측하면 (a) 프리오픈 갭 예상, (b) 갭 방향에 따른 진입 시각 조절에 쓸 수 있다.

데이터: FRED NASDAQCOM·VIXCLS(무료, 키 불필요) + index_daily(KOSDAQ)
정렬:   한국 거래일 T 의 갭은 **T 직전 미국 세션**(미국 날짜 < T) 종가로 설명한다.

사용:
    python3 scripts/index_gap_model.py
"""
from __future__ import annotations

import os
import urllib.request

import numpy as np
import pandas as pd
import psycopg2

CACHE = "/home/jhshi/analyist_dd/data/cache"
SERIES = {"NASDAQCOM": "nasdaq", "VIXCLS": "vix"}


def fetch(series: str) -> pd.DataFrame:
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"fred_{series}.csv")
    if not os.path.exists(path) or os.path.getsize(path) < 1000:
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read().decode("utf-8", "replace")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(data)
    df = pd.read_csv(path)
    df.columns = ["date", "value"]
    df["date"] = pd.to_datetime(df["date"])
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df.dropna()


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


def main() -> int:
    load_env()
    nas = fetch("NASDAQCOM").rename(columns={"value": "nasdaq"})
    vix = fetch("VIXCLS").rename(columns={"value": "vix"})
    us = nas.merge(vix, on="date", how="outer").sort_values("date")
    us["nasdaq_ret"] = us["nasdaq"].pct_change()
    us["vix_chg"] = us["vix"].pct_change()
    us = us.dropna(subset=["nasdaq_ret"])

    conn = psycopg2.connect(host="127.0.0.1", port=5434,
                            dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
                            user=os.environ.get("POSTGRES_USER", "stock_user"),
                            password=os.environ.get("POSTGRES_PASSWORD", ""))
    kq = pd.read_sql(
        "select trade_date, open, close from index_daily where index_code='KOSDAQ' order by trade_date", conn)
    conn.close()
    kq["trade_date"] = pd.to_datetime(kq["trade_date"])
    kq["prev_close"] = kq["close"].shift(1)
    kq["gap"] = kq["open"] / kq["prev_close"] - 1
    kq["intraday"] = kq["close"] / kq["open"] - 1
    kq = kq.dropna(subset=["gap"])

    # 한국일 T → T 직전 미국 세션(asof)
    merged = pd.merge_asof(kq.sort_values("trade_date"), us.sort_values("date"),
                           left_on="trade_date", right_on="date", direction="backward",
                           allow_exact_matches=False)
    merged = merged.dropna(subset=["nasdaq_ret"])
    print(f"표본 {len(merged)}일 · 미장 데이터 {us['date'].min():%Y-%m-%d}~{us['date'].max():%Y-%m-%d}")

    x = merged["nasdaq_ret"].to_numpy()
    g = merged["gap"].to_numpy()
    beta, alpha = np.polyfit(x, g, 1)
    pred = alpha + beta * x
    r2 = 1 - ((g - pred) ** 2).sum() / ((g - g.mean()) ** 2).sum()
    corr = float(np.corrcoef(x, g)[0, 1])
    print(f"\n[개장 갭 예측] gap = {alpha*100:+.3f}% + {beta:.3f}×NASDAQ야간")
    print(f"  상관 {corr:.3f} · R² {r2:.3f} · 잔차 표준편차 {np.std(g - pred)*100:.2f}%")
    same = ((x > 0) == (g > 0)).mean()
    print(f"  방향 일치(미장↑/갭↑ 또는 ↓/↓): {same:.1%}")

    for thr in (0.005, 0.01):
        big = np.abs(x) >= thr
        if big.sum() > 20:
            print(f"  |미장야간|>={thr:.1%} 인 날({int(big.sum())}일): 방향 일치 "
                  f"{((x[big] > 0) == (g[big] > 0)).mean():.1%} · 평균갭 {g[big].mean()*100:+.2f}%")

    # 갭 → 장중 방향 반전 여부(갭 추격 금지의 근거)
    up_gap = merged["gap"] > 0.005
    print(f"\n[갭 이후 장중] 갭 +0.5% 초과 {int(up_gap.sum())}일: "
          f"장중 평균 {merged.loc[up_gap,'intraday'].mean()*100:+.2f}% · "
          f"장중 상승비율 {(merged.loc[up_gap,'intraday'] > 0).mean():.1%}")
    dn_gap = merged["gap"] < -0.005
    print(f"                    갭 -0.5% 미만 {int(dn_gap.sum())}일: "
          f"장중 평균 {merged.loc[dn_gap,'intraday'].mean()*100:+.2f}% · "
          f"장중 상승비율 {(merged.loc[dn_gap,'intraday'] > 0).mean():.1%}")

    # 종가 방향(전일 종가 대비) AUC — 미장 특징을 넣으면 개선되는가
    y = (merged["close"] > merged["prev_close"]).astype(int).to_numpy()
    feats = {
        "미장만": np.column_stack([x]),
        "미장+VIX": np.column_stack([x, merged["vix_chg"].to_numpy(), merged["vix"].to_numpy()]),
    }
    print("\n[다음날 종가 방향 AUC]")
    for name, X in feats.items():
        aucs = []
        for i in range(200, len(y) - 1):
            mu, sd = X[:i].mean(0), X[:i].std(0)
            sd[sd == 0] = 1.0
            Xs = (X[:i] - mu) / sd
            Xb = np.hstack([np.ones((len(Xs), 1)), Xs])
            w = np.zeros(Xb.shape[1])
            for _ in range(200):
                p = 1 / (1 + np.exp(-np.clip(Xb @ w, -30, 30)))
                H = (Xb * (p * (1 - p))[:, None]).T @ Xb + np.eye(len(w)) * 1.0
                grad = Xb.T @ (p - y[:i]) + np.concatenate([[0.0], w[1:]])
                w -= np.linalg.solve(H, grad)
            z = w[0] + ((X[i] - mu) / sd) @ w[1:]
            aucs.append(float(1 / (1 + np.exp(-np.clip(z, -30, 30)))))
        preds = np.array(aucs)
        truth = y[200:len(y) - 1]
        pos, neg = preds[truth == 1], preds[truth == 0]
        order = np.argsort(preds)
        ranks = np.empty_like(order, float)
        ranks[order] = np.arange(1, len(preds) + 1)
        auc = (ranks[truth == 1].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))
        print(f"  {name:<8} AUC {auc:.3f} · 정확도 {((preds>=0.5).astype(int)==truth).mean():.1%} (표본 {len(truth)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
