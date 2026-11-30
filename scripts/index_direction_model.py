"""코스닥지수 방향 확률 모델 — 개별주 예측 대신 '시장 방향'을 예측한다.

WHY(2026-11-30 사용자 제안): 개별주 예측은 실서빙 IC 0.0065(t 0.41)로 사실상 정보가 없었다.
지수는 개별 잡음이 평균화되고(분산 감소), 표본이 '일 단위'로 겹치지 않아 학습이 안정적이며,
결과를 **노출 조절(진입 여부·사이징)** 로 바로 쓸 수 있다.

설계:
  타깃   다음 거래일 코스닥 종가수익률 > 0 (그리고 > +0.3% 보조)
  피처   전일까지의 정보만 — 지수 모멘텀·변동성, 시장 breadth(상승비율·ADR·중앙값·거래대금),
         KOSPI 대비 강도, (있으면) 미장 야간
  검증   확장창 walk-forward, 1일 purge, 폴드별 AUC/정확도/Brier + 확률 보정표
  판정   게이트 시뮬레이션: p>=문턱이면 노출 1, 아니면 0 → 지수 보유 대비 비교

사용:
    python3 scripts/index_direction_model.py --index KOSDAQ
"""
from __future__ import annotations

import argparse
import os

import numpy as np
import pandas as pd
import psycopg2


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


def pg():
    load_env()
    return psycopg2.connect(host="127.0.0.1", port=5434,
                            dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
                            user=os.environ.get("POSTGRES_USER", "stock_user"),
                            password=os.environ.get("POSTGRES_PASSWORD", ""))


def _us_frame() -> pd.DataFrame:
    """FRED NASDAQCOM·VIXCLS 캐시 → 일별 미장 특징(한국일 기준 asof 병합용)."""
    import pandas as pd

    frames = {}
    for series, col in (("NASDAQCOM", "us"), ("VIXCLS", "vix")):
        path = os.path.join("/home/jhshi/analyist_dd/data/cache", f"fred_{series}.csv")
        if not os.path.exists(path):
            return pd.DataFrame()
        d = pd.read_csv(path)
        d.columns = ["date", col]
        d["date"] = pd.to_datetime(d["date"])
        d[col] = pd.to_numeric(d[col], errors="coerce")
        frames[series] = d.dropna()
    us = frames["NASDAQCOM"].merge(frames["VIXCLS"], on="date", how="outer").sort_values("date")
    us["us_ret"] = us["us"].pct_change(fill_method=None)
    us["us_vix"] = us["vix"]
    us["us_vix_chg"] = us["vix"].pct_change(fill_method=None)
    return us[["date", "us_ret", "us_vix", "us_vix_chg"]].dropna(subset=["us_ret"])


def build_dataset(index_name: str) -> pd.DataFrame:
    conn = pg()
    idx = pd.read_sql(
        "select trade_date, open, high, low, close, volume from index_daily "
        "where index_code = %s order by trade_date", conn, params=(index_name,))
    kospi = pd.read_sql(
        "select trade_date, close from index_daily where index_code='KOSPI' order by trade_date", conn)
    breadth = pd.read_sql("""
        select trade_date,
               count(*) as n,
               avg(case when close_price > open_price then 1.0 else 0.0 end) as up_ratio,
               percentile_cont(0.5) within group (order by (close_price/open_price - 1)) as med_ret,
               stddev(close_price/open_price - 1) as disp,
               sum(trading_value) as tv
        from market_data where open_price > 0 and close_price > 0
        group by trade_date order by trade_date
    """, conn)
    conn.close()

    for df in (idx, kospi, breadth):
        df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = idx.merge(kospi.rename(columns={"close": "kospi_close"}), on="trade_date", how="left")
    df = df.merge(breadth, on="trade_date", how="left").sort_values("trade_date").reset_index(drop=True)

    df["ret"] = df["close"].pct_change()
    for lag in (1, 2, 3, 5):
        df[f"ret_lag{lag}"] = df["ret"].shift(lag)
    df["vol5"] = df["ret"].rolling(5).std().shift(1)
    df["vol20"] = df["ret"].rolling(20).std().shift(1)
    df["mom20"] = (df["close"] / df["close"].shift(20) - 1).shift(1)
    df["kospi_ret"] = df["kospi_close"].pct_change()
    df["spread"] = (df["kospi_ret"] - df["ret"]).shift(1)
    df["tv_ratio"] = (df["tv"] / df["tv"].rolling(20).mean()).shift(1)
    df["adr"] = (df["up_ratio"] / (1 - df["up_ratio"]).clip(lower=1e-6)).shift(1)
    for col in ("up_ratio", "med_ret", "disp"):
        df[col] = df[col].shift(1)
    df["intraday"] = ((df["close"] - df["open"]) / df["open"]).shift(1)

    # 미장 야간(NASDAQ·VIX) — 한국일 T 는 T 직전 미국 세션 종가를 쓴다.
    us = _us_frame()
    if not us.empty:
        df = pd.merge_asof(df.sort_values("trade_date"), us.sort_values("date"),
                           left_on="trade_date", right_on="date", direction="backward",
                           allow_exact_matches=False)
        df["us_ret5"] = df["us_ret"].rolling(5).mean()
    else:
        for c in ("us_ret", "us_ret5", "us_vix", "us_vix_chg"):
            df[c] = 0.0

    df["y"] = (df["ret"].shift(-1) > 0).astype(int)
    df["y_strong"] = (df["ret"].shift(-1) > 0.003).astype(int)
    df["fwd_ret"] = df["ret"].shift(-1)
    return df.dropna(subset=["ret_lag5", "vol20", "up_ratio", "fwd_ret"]).reset_index(drop=True)


FEATURES = ["ret_lag1", "ret_lag2", "ret_lag3", "ret_lag5", "vol5", "vol20", "mom20",
            "spread", "tv_ratio", "up_ratio", "med_ret", "disp", "adr", "intraday",
            "us_ret", "us_ret5", "us_vix", "us_vix_chg"]


def _fit_logistic(X: np.ndarray, y: np.ndarray, l2: float = 1.0, iters: int = 400) -> np.ndarray:
    """L2 로지스틱 회귀(뉴턴법) — sklearn 없이 동작하도록 직접 구현."""
    n, d = X.shape
    Xb = np.hstack([np.ones((n, 1)), X])
    w = np.zeros(d + 1)
    for _ in range(iters):
        z = Xb @ w
        p = 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))
        grad = Xb.T @ (p - y) + l2 * np.concatenate([[0.0], w[1:]])
        W = p * (1 - p)
        H = (Xb * W[:, None]).T @ Xb + l2 * np.diag(np.concatenate([[0.0], np.ones(d)]))
        try:
            step = np.linalg.solve(H, grad)
        except np.linalg.LinAlgError:
            step = grad * 0.01
        w -= step
        if np.max(np.abs(step)) < 1e-6:
            break
    return w


def _auc(y: np.ndarray, p: np.ndarray) -> float:
    pos, neg = p[y == 1], p[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return float("nan")
    order = np.argsort(p)
    ranks = np.empty_like(order, dtype=float)
    ranks[order] = np.arange(1, len(p) + 1)
    return float((ranks[y == 1].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def walk_forward(df: pd.DataFrame, min_train: int = 200, target: str = "y") -> dict:
    X_all = df[FEATURES].to_numpy(dtype=float)
    Y_all = df[target].to_numpy(dtype=float)
    preds, truth, dates = [], [], []
    for i in range(min_train, len(df) - 1):
        X_tr, y_tr = X_all[:i], Y_all[:i]
        mu, sd = X_tr.mean(0), X_tr.std(0)
        sd[sd == 0] = 1.0
        w = _fit_logistic((X_tr - mu) / sd, y_tr)
        x = (X_all[i:i + 1] - mu) / sd
        z = w[0] + x @ w[1:]
        preds.append(float(1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))))
        truth.append(int(Y_all[i]))
        dates.append(df["trade_date"].iloc[i])

    preds, truth = np.array(preds), np.array(truth)
    acc = float(((preds >= 0.5).astype(int) == truth).mean())
    brier = float(np.mean((preds - truth) ** 2))
    return {"preds": preds, "truth": truth, "dates": dates, "auc": _auc(truth, preds),
            "acc": acc, "brier": brier, "base": float(truth.mean())}


def gate_sim(df: pd.DataFrame, res: dict, threshold: float) -> dict:
    fwd = df["fwd_ret"].iloc[len(df) - len(res["preds"]):].to_numpy()
    on = res["preds"] >= threshold
    strat = float(np.where(on, fwd, 0.0).sum())
    hold = float(fwd.sum())
    days_on = int(on.sum())
    return {"strat": strat, "hold": hold, "days_on": days_on,
            "hit_days": int((fwd[on] > 0).sum()), "days": int(on.sum())}


def calibration(res: dict) -> list[tuple[str, int, float, float]]:
    bins = [(0, 0.4), (0.4, 0.45), (0.45, 0.5), (0.5, 0.55), (0.55, 0.6), (0.6, 1.0)]
    out = []
    for lo, hi in bins:
        sel = (res["preds"] >= lo) & (res["preds"] < hi)
        if sel.sum() == 0:
            continue
        out.append((f"{lo:.2f}~{hi:.2f}", int(sel.sum()),
                    float(res["preds"][sel].mean()), float(res["truth"][sel].mean())))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", default="KOSDAQ")
    ap.add_argument("--min-train", type=int, default=200)
    args = ap.parse_args()

    df = build_dataset(args.index)
    print(f"{args.index} 표본 {len(df)}일 ({df['trade_date'].min():%Y-%m-%d} ~ {df['trade_date'].max():%Y-%m-%d}) · 상승일 비율 {df['y'].mean():.1%}")

    for target, label in (("y", "다음날 상승(>0)"), ("y_strong", "다음날 +0.3% 초과")):
        res = walk_forward(df, args.min_train, target)
        print(f"\n== {label} ==")
        print(f"  표본 {len(res['preds'])}일 · AUC {res['auc']:.4f} · 정확도 {res['acc']:.1%} · Brier {res['brier']:.4f} (기저 {res['base']:.1%})")
        for thr in (0.5, 0.55, 0.6):
            g = gate_sim(df, res, thr)
            if g["days"] == 0:
                continue
            print(f"  문턱 {thr:.2f}: 노출 {g['days_on']}일 · 승률 {g['hit_days']/g['days']:.1%} · "
                  f"누적 {g['strat']:+.2%} (보유 {g['hold']:+.2%})")

    res = walk_forward(df, args.min_train, "y")
    print("\n확률 보정 (예측확률 구간 → 실제 상승비율)")
    for name, n, pred, actual in calibration(res):
        print(f"  {name}  n={n:>4}  예측 {pred:.1%}  실제 {actual:.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
