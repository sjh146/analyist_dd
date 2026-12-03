"""시장이 좋은 날 목표를 늘리면 이기는가 — 국면별(코스닥 등락) 목표·보유시간 측정.

WHY(2026-12-03 사용자): "장 좋을 것 같을 때는 좀 더 기다리는 게 맞는 것일지도".
지금 규칙은 시장 상태와 무관하게 손절 1.2% / 목표 8% / 보유 90분이다. 같은 분봉 표본을
코스닥 당일 등락으로 나눠(상승 +0.5% 초과 / 보합 / 하락 -0.5% 미만), 목표 8·10·12% 와
보유 90·120분을 비교한다. 국면별로 최적이 다르면 조건부 규칙의 근거가 된다.

주의: 코스닥 '당일' 등락은 사후값이다. 이 측정은 "그날 시장이 올랐을 때 어떤 목표가
유리했는가"를 보는 진단이고, 실시간 판정에는 p_up(전일 07:50 산출)을 써야 한다.
p_up 이력이 60세션 쌓이면 그때 p_up 기준으로 재측정한다.
"""
from __future__ import annotations

import os
from collections import defaultdict

import numpy as np
import psycopg2

STOP = 0.012
COST = 0.23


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


def kosdaq_returns(cur) -> dict[str, float]:
    cur.execute("""select trade_date::text, close::float8 from index_daily
                   where index_code = 'KOSDAQ' order by trade_date""")
    rows = cur.fetchall()
    out, prev = {}, None
    for d, c in rows:
        if prev and prev > 0:
            out[d] = (c / prev - 1) * 100.0
        prev = c
    return out


def simulate(px, entry, target, hold_cap):
    stop_px, tp_px = entry * (1 - STOP), entry * (1 + target)
    for idx, p in enumerate(px):
        if idx >= hold_cap:
            return (p / entry - 1) * 100
        if p <= stop_px:
            return -STOP * 100
        if p >= tp_px:
            return target * 100
    return (px[-1] / entry - 1) * 100


def main() -> int:
    load_env()
    conn = psycopg2.connect(host="127.0.0.1", port=5434,
                            dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
                            user=os.environ.get("POSTGRES_USER", "stock_user"),
                            password=os.environ.get("POSTGRES_PASSWORD", ""))
    cur = conn.cursor()
    idx = kosdaq_returns(cur)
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
    conn_days = sorted({d for _, d in info})

    buckets = {"상승(+0.5%↑)": [], "보합": [], "하락(-0.5%↓)": []}
    for key, (atr, o) in info.items():
        if not (4.75 <= atr <= 10.3):
            continue
        series = bars.get(key)
        if not series:
            continue
        px = [p for _, p in sorted(series)]
        r = idx.get(key[1])
        name = "보합" if r is None or -0.5 <= r <= 0.5 else ("상승(+0.5%↑)" if r > 0.5 else "하락(-0.5%↓)")
        buckets[name].append((px, o, atr))

    print(f"표본일 {len(conn_days)}일 · 손절 {STOP*100:.1f}% · 비용 {COST}%\n")
    scen = [(0.08, 90), (0.08, 120), (0.10, 90), (0.10, 120), (0.12, 120)]
    print(f"{'국면':<14}{'표본':>6}  " + "".join(f"{f'{int(t*100)}%/{h}분':>13}" for t, h in scen))
    grand = {s: [] for s in scen}
    for name, items in buckets.items():
        if len(items) < 100:
            print(f"{name:<14}{len(items):>6}  표본 부족")
            continue
        cells = []
        for target, cap in scen:
            vals = [simulate(px, o, target, cap) - COST for px, o, _ in items]
            arr = np.array(vals)
            grand[(target, cap)].append(arr.mean())
            cells.append(f"{arr.mean():>8.3f}%(t{arr.mean()/(arr.std(ddof=1)/np.sqrt(len(arr))):>4.1f})")
        print(f"{name:<14}{len(items):>6}  " + "".join(f"{c:>13}" for c in cells))

    print("\n전체 평균")
    for (target, cap), means in grand.items():
        if means:
            print(f"  목표 {int(target*100)}% / {cap}분 : {np.mean(means):+.3f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
