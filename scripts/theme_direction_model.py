"""테마별 지수 방향 확률 — 개별주 대신 '테마'를 하나의 자산처럼 다룬다.

WHY(2026-11-30 사용자 지시): "개별주보다 코스닥·코스피 지수와 특정 테마 섹터별로 확률을
측정하고 적용하는 게 낫겠다". 개별주 예측은 IC 0.0065 로 정보가 없었고, 테마는 구성종목
잡음이 평균화되어 방향 예측이 상대적으로 안정적이다.

만드는 것:
  1) theme_index_daily — stock_themes 구성종목의 동일가중 일간 수익률·상승비율·거래대금
     (theme_daily 는 59일뿐이라 market_data 로 2023년부터 재구성한다)
  2) 테마별 walk-forward 방향확률(다음날 테마 수익률 > 0)
  3) 오늘 기준 테마 확률 → data/state/theme_probabilities.json (피드가 참조)

사용:
    python3 scripts/theme_direction_model.py --rebuild      # 지수 재구성 후 학습
    python3 scripts/theme_direction_model.py                # 기존 테이블로 학습
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime

import numpy as np
import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

OUT = "/home/jhshi/analyist_dd/data/state/theme_probabilities.json"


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


def rebuild(conn) -> int:
    cur = conn.cursor()
    cur.execute("""
        create table if not exists theme_index_daily (
            theme text not null, trade_date date not null,
            members int, avg_ret_pct double precision, up_ratio double precision,
            trading_value double precision, primary key (theme, trade_date)
        )
    """)
    cur.execute("""
        insert into theme_index_daily (theme, trade_date, members, avg_ret_pct, up_ratio, trading_value)
        select st.theme, m.trade_date, count(*) as members,
               avg((m.close_price / nullif(m.open_price,0) - 1) * 100) as avg_ret_pct,
               avg(case when m.close_price > m.open_price then 1.0 else 0.0 end) as up_ratio,
               sum(m.trading_value) as trading_value
        from market_data m
        join stock_themes st on st.stock_code = m.stock_code
        where m.open_price > 0 and m.close_price > 0
        group by st.theme, m.trade_date
        on conflict (theme, trade_date) do update
          set members = excluded.members, avg_ret_pct = excluded.avg_ret_pct,
              up_ratio = excluded.up_ratio, trading_value = excluded.trading_value
    """)
    conn.commit()
    cur.execute("select count(*), count(distinct theme), count(distinct trade_date) from theme_index_daily")
    n, t, d = cur.fetchone()
    print(f"theme_index_daily: {n:,}행 · 테마 {t} · 거래일 {d}")
    return n


def _fit_logistic(X: np.ndarray, y: np.ndarray, l2: float = 1.0, iters: int = 300) -> np.ndarray:
    n, d = X.shape
    Xb = np.hstack([np.ones((n, 1)), X])
    w = np.zeros(d + 1)
    for _ in range(iters):
        z = np.clip(Xb @ w, -30, 30)
        p = 1.0 / (1.0 + np.exp(-z))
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


FEATURES = ["ret_lag1", "ret_lag2", "ret5", "vol10", "up_ratio", "tv_ratio", "rs_market", "mkt_ret"]


def build_theme_frame(conn, theme: str) -> pd.DataFrame:
    df = pd.read_sql(
        "select trade_date, avg_ret_pct, up_ratio, trading_value, members from theme_index_daily "
        "where theme = %s order by trade_date", conn, params=(theme,))
    mkt = pd.read_sql(
        "select trade_date, close from index_daily where index_code='KOSDAQ' order by trade_date", conn)
    if df.empty:
        return df
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    mkt["trade_date"] = pd.to_datetime(mkt["trade_date"])
    mkt["mkt_ret"] = mkt["close"].pct_change()
    df = df.merge(mkt[["trade_date", "mkt_ret"]], on="trade_date", how="left").sort_values("trade_date")

    r = df["avg_ret_pct"] / 100.0
    df["ret_lag1"] = r.shift(1)
    df["ret_lag2"] = r.shift(2)
    df["ret5"] = r.rolling(5).mean().shift(1)
    df["vol10"] = r.rolling(10).std().shift(1)
    df["up_ratio"] = df["up_ratio"].shift(1)
    df["tv_ratio"] = (df["trading_value"] / df["trading_value"].rolling(20).mean()).shift(1)
    df["rs_market"] = (r - df["mkt_ret"]).rolling(5).mean().shift(1)
    df["mkt_ret"] = df["mkt_ret"].shift(1)
    df["y"] = (r.shift(-1) > 0).astype(int)
    df["fwd"] = r.shift(-1)
    return df.dropna(subset=FEATURES + ["fwd"]).reset_index(drop=True)


def walk_forward(df: pd.DataFrame, min_train: int = 120) -> dict:
    X = df[FEATURES].to_numpy(float)
    Y = df["y"].to_numpy(float)
    preds, truth, fwd = [], [], []
    for i in range(min_train, len(df) - 1):
        mu, sd = X[:i].mean(0), X[:i].std(0)
        sd[sd == 0] = 1.0
        w = _fit_logistic((X[:i] - mu) / sd, Y[:i])
        z = np.clip(w[0] + ((X[i] - mu) / sd) @ w[1:], -30, 30)
        preds.append(1.0 / (1.0 + np.exp(-z)))
        truth.append(int(Y[i]))
        fwd.append(float(df["fwd"].iloc[i]))
    return {"preds": np.array(preds), "truth": np.array(truth), "fwd": np.array(fwd),
            "auc": _auc(np.array(truth), np.array(preds)),
            "acc": float(((np.array(preds) >= 0.5).astype(int) == np.array(truth)).mean()),
            "base": float(np.mean(truth)) if truth else float("nan")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--min-train", type=int, default=120)
    ap.add_argument("--top", type=int, default=8)
    args = ap.parse_args()

    conn = pg()
    if args.rebuild:
        rebuild(conn)
    cur = conn.cursor()
    cur.execute("select theme, count(*) from theme_index_daily group by 1 order by 2 desc")
    themes = [t for t, n in cur.fetchall() if n >= 150]
    print(f"학습 대상 테마 {len(themes)}개 (구성 {len(themes)} · 150일 이상)")

    rows, latest = [], []
    for theme in themes:
        df = build_theme_frame(conn, theme)
        if len(df) < args.min_train + 30:
            continue
        res = walk_forward(df, args.min_train)
        if len(res["preds"]) == 0:
            continue
        on = res["preds"] >= 0.55
        rows.append({
            "theme": theme, "n": len(res["preds"]), "auc": res["auc"], "acc": res["acc"],
            "base": res["base"],
            "gate_ret": float(np.where(on, res["fwd"], 0.0).sum()),
            "hold_ret": float(res["fwd"].sum()),
            "gate_days": int(on.sum()),
        })
        # 오늘 예측: 전체 데이터로 학습해 마지막 행 확률
        X = df[FEATURES].to_numpy(float)
        Y = df["y"].to_numpy(float)
        mu, sd = X.mean(0), X.std(0)
        sd[sd == 0] = 1.0
        w = _fit_logistic((X - mu) / sd, Y)
        z = np.clip(w[0] + ((X[-1] - mu) / sd) @ w[1:], -30, 30)
        latest.append({"theme": theme, "date": str(df["trade_date"].iloc[-1].date()),
                       "p_up": float(1.0 / (1.0 + np.exp(-z)))})
    conn.close()

    rep = pd.DataFrame(rows).sort_values("auc", ascending=False)
    print(f"\n{'테마':<18}{'표본':>6}{'AUC':>8}{'정확도':>8}{'기저':>7}{'게이트누적':>10}{'보유누적':>10}")
    for _, r in rep.iterrows():
        print(f"{r['theme'][:18]:<18}{int(r['n']):>6}{r['auc']:>8.3f}{r['acc']:>7.1%}{r['base']:>7.1%}"
              f"{r['gate_ret']:>9.2%}{r['hold_ret']:>9.2%}")
    print(f"\nAUC 평균 {rep['auc'].mean():.3f} · 0.55 초과 테마 {(rep['auc'] > 0.55).sum()}/{len(rep)}")

    latest.sort(key=lambda x: -x["p_up"])
    print("\n오늘 기준 상승확률 상위")
    for row in latest[:args.top]:
        print(f"  {row['theme'][:20]:<20} {row['p_up']:.1%}  ({row['date']})")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"generated_at": datetime.now().astimezone().isoformat(),
                   "model": "logistic_walkforward", "themes": latest,
                   "auc_mean": float(rep["auc"].mean()) if len(rep) else None}, fh,
                  ensure_ascii=False, indent=2)
    print(f"\n저장: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
