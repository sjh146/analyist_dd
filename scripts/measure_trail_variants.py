"""트레일 무장/반납 조합 측정 — '올랐을 때 안 팔고 되돌려 손절'을 줄일 수 있는가.

WHY(2026-12-03 사용자 지적): 250060 모비스가 +2.94%(3,305)까지 올랐다가 10:42에
-0.79%(3,185) tick stop 으로 청산됐다. 트레일 무장선이 3.5% 라 +2.94% 에서는 무장되지
않아 아무 보호도 없이 되돌림을 다 맞았다. 무장선을 낮추면 이런 되돌림을 막지만,
정상적인 눌림에서도 조기 청산되어 상방을 잃는다 — 어느 쪽이 이기는지 잰다.

측정 조건(실운영과 동일):
  손절 1.2% · 목표 8% · 보유 90분 상한 · 비용 왕복 0.23%
  표본: 유동성 50억+ · ATR 4.75~10.3% (실제 진입 밴드)

사용:
    python3 scripts/measure_trail_variants.py
"""
from __future__ import annotations

import os
from collections import defaultdict

import numpy as np
import psycopg2

STOP = 0.012
TARGET = 0.08
COST = 0.23
HOLD_CAP = 90
SLOTS = 3
CAP_PER_DAY = 6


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


def simulate(series, entry, arm, give):
    """분봉 종가 경로에서 손절/목표/트레일/시간청산을 순서대로 판정한다."""
    stop_px = entry * (1 - STOP)
    tp_px = entry * (1 + TARGET)
    peak = entry
    armed = arm <= 0
    for idx, px in enumerate(series):
        if idx >= HOLD_CAP:
            return (px / entry - 1) * 100, idx
        if px > peak:
            peak = px
        if not armed and peak >= entry * (1 + arm):
            armed = True
        if px <= stop_px:
            return -STOP * 100, idx + 1
        if px >= tp_px:
            return TARGET * 100, idx + 1
        if armed and give > 0 and px <= peak * (1 - give):
            return (px / entry - 1) * 100, idx + 1
    return (series[-1] / entry - 1) * 100, len(series)


def main() -> int:
    load_env()
    conn = psycopg2.connect(host="127.0.0.1", port=5434,
                            dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
                            user=os.environ.get("POSTGRES_USER", "stock_user"),
                            password=os.environ.get("POSTGRES_PASSWORD", ""))
    cur = conn.cursor()
    cur.execute("""
        select stock_code, trade_date::text, open_price::float8, high_price::float8,
               low_price::float8, close_price::float8, trading_value::float8
        from market_data where open_price > 0 order by stock_code, trade_date
    """)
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

    variants = [
        ("무장없음(손절/목표만)", 0.0, 0.0),
        ("arm 5.6% / give 1.6%", 0.056, 0.016),
        ("arm 3.5% / give 1.0%", 0.035, 0.010),
        ("arm 2.0% / give 1.0%", 0.020, 0.010),
        ("arm 1.5% / give 1.0%", 0.015, 0.010),
        ("arm 1.5% / give 0.8%", 0.015, 0.008),
        ("arm 1.0% / give 0.7%", 0.010, 0.007),
        ("arm 0.8% / give 0.5%", 0.008, 0.005),
    ]

    print(f"손절 {STOP*100:.1f}% · 목표 {TARGET*100:.0f}% · 90분 상한 · 비용 {COST}%\n")
    print(f"{'트레일':<24}{'표본':>7}{'순기대':>9}{'t':>7}{'보유분':>7}{'건/일':>6}{'일기대':>9}")
    base = None
    for name, arm, give in variants:
        out = []
        for key, (atr, o) in info.items():
            if not (4.75 <= atr <= 10.3):
                continue
            series = bars.get(key)
            if not series:
                continue
            px = [p for _, p in sorted(series)]
            r, held = simulate(px, o, arm, give)
            out.append((r - COST, held))
        if len(out) < 30:
            print(f"{name:<24} 표본 부족")
            continue
        arr = np.array(out)
        p = arr[:, 0]
        t = p.mean() / (p.std(ddof=1) / np.sqrt(len(p)))
        hold = float(np.median(arr[:, 1]))
        per_day = min(CAP_PER_DAY, SLOTS * (380.0 / max(hold, 1.0)))
        daily = p.mean() * per_day
        if base is None:
            base = p.mean()
        delta = "" if base == p.mean() else f"  (기준 대비 {p.mean()-base:+.3f}%p)"
        print(f"{name:<24}{len(p):>7}{p.mean():>8.3f}%{t:>7.2f}{hold:>7.0f}"
              f"{per_day:>6.1f}{daily:>8.2f}%{delta}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
