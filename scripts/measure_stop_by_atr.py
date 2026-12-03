"""ATR 비례 손절 vs 고정 0.75% — '고변동 종목에 0.75% 손절'이 정말 손해인지 잰다.

WHY(2026-11-30 게이트웨이 세션 질의 B): 오늘 5건 전부 ATR 6.7~7.5% 인데 손절이 0.75%
고정이었다. 0.75% ÷ 7.4% ≈ 10% — 하루 변동폭의 1/10이라 1분 안에 털린다.
그래서 같은 분봉 표본에서 손절만 바꿔 기대값을 비교한다.

  A) 고정 0.75%
  B) clamp(0.5×ATR, 1.5%, 4%)      ← 게이트웨이 제안
  C) clamp(0.3×ATR, 1.0%, 3%)

목표는 셋 다 +5%. 비용은 왕복 0.23%(지정가 청산 기준)로 동일하게 차감한다.
ATR 4.75~10.3% 구간(실제 진입 밴드)만 본다.

사용:
    python3 scripts/measure_stop_by_atr.py
"""
from __future__ import annotations

import os
from collections import defaultdict

import numpy as np
import psycopg2

TARGET = 0.05
COST = 0.23
HOLD_CAP_BARS = 90   # 실운영 max_hold_90m 과 동일 — 시간 손절이 있으면 목표 도달 전에 끝난다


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

    def payoff_series(stop_of, target=None):
        out = []
        for key, (atr, o) in info.items():
            if not (4.75 <= atr <= 10.3):
                continue
            series = bars.get(key)
            if not series:
                continue
            stop = stop_of(atr)
            tgt = TARGET if target is None else target
            up, dn = o * (1 + tgt), o * (1 - stop)
            p = None
            held = 0
            ordered = sorted(series)
            for idx, (_, px) in enumerate(ordered):
                if idx >= HOLD_CAP_BARS:
                    p = (px / o - 1) * 100
                    held = idx
                    break
                if px >= up:
                    p = tgt * 100
                    held = idx + 1
                    break
                if px <= dn:
                    p = -stop * 100
                    held = idx + 1
                    break
            if p is None:
                p = (ordered[-1][1] / o - 1) * 100
                held = len(ordered)
            out.append((atr, p - COST, held))
        return np.array(out)

    scenarios = {
        "A 고정 0.75%/5%": (lambda atr: 0.0075, TARGET),
        "D max(.75,15ATR)/5%": (lambda atr: max(0.0075, 0.15 * atr / 100), TARGET),
        "F max(.75,25ATR)/5%": (lambda atr: max(0.0075, 0.25 * atr / 100), TARGET),
        "G 1.5%/10%": (lambda atr: 0.015, 0.10),
        "H 2.0%/13.3%": (lambda atr: 0.020, 0.1333),
        "I 1.2%/8%": (lambda atr: 0.012, 0.08),
        "J 1.5%/7.5%": (lambda atr: 0.015, 0.075),
    }
    print(f"표본: 유동성 50억+ · ATR 4.75~10.3% · 목표 +5% · 비용 {COST}%\n")
    print(f"{'시나리오':<24}{'표본':>7}{'순기대':>9}{'t':>7}{'승(목표)':>9}{'손절률':>8}{'보유분':>7}{'건/일':>6}{'일기대':>10}")
    for name, fn in scenarios.items():
        arr = payoff_series(fn[0] if isinstance(fn, tuple) else fn,
                            fn[1] if isinstance(fn, tuple) else None)
        if len(arr) < 30:
            print(f"{name:<24} 표본 부족")
            continue
        p = arr[:, 1]
        t = p.mean() / (p.std(ddof=1) / np.sqrt(len(p)))
        hold = float(np.median(arr[:, 2])) if arr.shape[1] > 2 else 0.0
        slots = 3
        per_day = min(6.0, slots * (380.0 / max(hold, 1.0)))
        daily = p.mean() * per_day
        print(f"{name:<24}{len(p):>7}{p.mean():>8.3f}%{t:>7.2f}"
              f"{np.mean(p >= (fn[1] if isinstance(fn, tuple) else TARGET)*100 - COST - 0.01):>8.1%}"
              f"{np.mean(p <= -1):>8.1%}{hold:>7.0f}{per_day:>6.1f}{daily:>9.2f}%")

    print("\nATR 구간별 (A 시나리오)")
    arr = payoff_series(lambda atr: 0.0075, TARGET)
    for lo, hi in ((4.75, 6.25), (6.25, 7.7), (7.7, 10.3)):
        sel = arr[(arr[:, 0] >= lo) & (arr[:, 0] < hi)]
        if len(sel) > 30:
            print(f"  ATR {lo:.2f}~{hi:.2f}%: n={len(sel):>5} 평균 {sel[:,1].mean():+.3f}% "
                  f"t={sel[:,1].mean()/(sel[:,1].std(ddof=1)/np.sqrt(len(sel))):+.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
