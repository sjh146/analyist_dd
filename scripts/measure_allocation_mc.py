"""배분 방식 비교 — '적게 먹어도 계좌가 우상향하는가'를 확률로 답한다.

WHY(2026-12-03 사용자): 건당 이익 크기보다 장기 우상향이 중요하다. 같은 총노출 30%에서
  · 현재: 슬롯1 = 종목상한 25%, 슬롯2 = 남은 잔액(≈5%)  → 실질 1.25 종목
  · F안:  슬롯당 15% + 15%                             → 실질 2 종목
어느 쪽이 240거래일 뒤 중앙값·하위 5%·최대낙폭에서 유리한지 부트스트랩으로 잰다.

입력: 측정된 건당 수익률 분포(손절 1.2%/목표 8%/90분 상한, 4,154 표본)를 재사용한다.
"""
from __future__ import annotations

import os
from collections import defaultdict

import numpy as np
import psycopg2

STOP, TARGET, COST, HOLD_CAP = 0.012, 0.08, 0.23, 90
DAYS, TRADES_PER_DAY, PATHS = 240, 6, 5000
START = 246_755.0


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


def trade_returns() -> np.ndarray:
    conn = psycopg2.connect(host="127.0.0.1", port=5434,
                            dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
                            user=os.environ.get("POSTGRES_USER", "stock_user"),
                            password=os.environ.get("POSTGRES_PASSWORD", ""))
    cur = conn.cursor()
    cur.execute("""select stock_code, trade_date::text, open_price::float8, high_price::float8,
                          low_price::float8, close_price::float8, trading_value::float8
                   from market_data where open_price > 0 order by stock_code, trade_date""")
    rows = cur.fetchall()
    cur.execute("""select stock_code, trade_date::text, time, close_price::float8
                   from minute_bars_unified where close_price > 0
                   order by stock_code, trade_date, time""")
    bars = defaultdict(list)
    for c, d, t, p in cur.fetchall():
        bars[(str(c), d)].append((int(t), p))
    conn.close()

    trs, info, prev = defaultdict(list), {}, {}
    for c, d, o, h, l, cl, tv in rows:
        pc = prev.get(c, cl)
        trs[c].append(max(h - l, abs(h - pc), abs(l - pc)))
        prev[c] = cl
        if len(trs[c]) >= 7 and cl > 0 and tv and tv >= 5e9:
            info[(c, d)] = (float(np.mean(trs[c][-14:])) / cl * 100.0, float(o))

    out = []
    for key, (atr, o) in info.items():
        if not (4.75 <= atr <= 10.3):
            continue
        series = bars.get(key)
        if not series:
            continue
        px = [p for _, p in sorted(series)]
        stop_px, tp_px, peak = o * (1 - STOP), o * (1 + TARGET), o
        ret = None
        for idx, p in enumerate(px):
            if idx >= HOLD_CAP:
                ret = (p / o - 1) * 100
                break
            peak = max(peak, p)
            if p <= stop_px:
                ret = -STOP * 100
                break
            if p >= tp_px:
                ret = TARGET * 100
                break
        if ret is None:
            ret = (px[-1] / o - 1) * 100
        out.append(ret - COST)
    return np.array(out)


def simulate(returns: np.ndarray, weights: list[float], rng: np.random.Generator) -> dict:
    r = returns / 100.0
    eq = np.full(PATHS, START)
    peak = eq.copy()
    mdd = np.zeros(PATHS)
    for _ in range(DAYS):
        for w in weights:
            draw = rng.choice(r, size=PATHS, replace=True)
            eq *= (1.0 + w * draw)
            peak = np.maximum(peak, eq)
            mdd = np.maximum(mdd, 1.0 - eq / peak)
    return {
        "median": float(np.median(eq)),
        "p05": float(np.percentile(eq, 5)),
        "p95": float(np.percentile(eq, 95)),
        "mdd_median": float(np.median(mdd)) * 100,
        "mdd_p95": float(np.percentile(mdd, 95)) * 100,
        "loss_prob": float(np.mean(eq < START)),
    }


def main() -> int:
    load_env()
    rets = trade_returns()
    print(f"건당 수익률 분포 n={len(rets)} · 평균 {rets.mean():+.3f}% · 표준편차 {rets.std():.2f}%"
          f" · 승 {np.mean(rets > 0)*100:.1f}%")
    print(f"가정: 240거래일 · 하루 {TRADES_PER_DAY}건 · 총노출 30% · 시작 {START:,.0f}원\n")
    scenarios = {
        "현재 25% + 잔액5%": [0.25, 0.05] * (TRADES_PER_DAY // 2),
        "F안 15% + 15%": [0.15, 0.15] * (TRADES_PER_DAY // 2),
        "집중 30% 단일": [0.30] + [0.0] * (TRADES_PER_DAY - 1),
    }
    print(f"{'배분':<20}{'중앙':>12}{'하위5%':>12}{'상위95%':>12}{'낙폭중앙':>9}{'낙폭95%':>8}{'손실확률':>9}")
    for i, (name, w) in enumerate(scenarios.items()):
        res = simulate(rets, w, np.random.default_rng(20261203 + i))
        print(f"{name:<20}{res['median']:>12,.0f}{res['p05']:>12,.0f}{res['p95']:>12,.0f}"
              f"{res['mdd_median']:>8.1f}%{res['mdd_p95']:>7.1f}%{res['loss_prob']:>8.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
