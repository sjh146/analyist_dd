"""돌파 원칙의 일봉 검증 — 3년치로 표본을 확보한다.

분봉은 KIS·네이버 모두 과거 제공이 안 되어(최신 30봉 고정) 50거래일치뿐이다.
같은 원칙을 일봉 스케일로 옮겨 3년 표본으로 판정한다.

  진입: 종가가 직전 20일 고가를 넘고, 거래량이 20일 평균의 N배 이상 → 다음날 시가 진입
  손절: 진입가 -1×ATR20 (또는 -3%, 더 가까운 쪽)
  목표: R배수(1:2, 1:3) 또는 최대보유 D일
  비용: 왕복 0.23%

사용:
    python3 scripts/measure_breakout_daily.py
"""
from __future__ import annotations

import os
import statistics
from collections import defaultdict

import psycopg2

COST = 0.23
MIN_VALUE = 5_000_000_000
VOL_MULTS = (1.5, 2.0, 3.0)
R_TARGETS = (1.5, 2.0, 3.0)
HOLD_DAYS = 10


def load_env(path: str = "/home/jhshi/analyist_dd/.env") -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def connect():
    return psycopg2.connect(
        host="127.0.0.1", port=5434,
        dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
        user=os.environ.get("POSTGRES_USER", "stock_user"),
        password=os.environ.get("POSTGRES_PASSWORD", ""),
    )


def main() -> int:
    load_env()
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        select stock_code, trade_date, open_price::float8, high_price::float8,
               low_price::float8, close_price::float8, volume::float8, trading_value::float8
        from market_data where close_price > 0 and volume > 0
        order by stock_code, trade_date
    """)
    series: dict[str, list[tuple]] = defaultdict(list)
    for code, date, op, high, low, close, vol, tv in cur.fetchall():
        series[str(code)].append((date, op, high, low, close, vol, tv or 0.0))
    conn.close()

    cur = connect().cursor()
    cur.execute("select trade_date, close::float8 from index_daily where index_code='KOSDAQ' order by trade_date")
    idx_rows = cur.fetchall()
    regime_up: dict[object, bool] = {}
    for i in range(20, len(idx_rows)):
        window = [r[1] for r in idx_rows[i - 20:i]]
        regime_up[idx_rows[i][0]] = idx_rows[i][1] > sum(window) / len(window)

    results: dict[tuple, list[float]] = defaultdict(list)
    hold_days: dict[tuple, list[int]] = defaultdict(list)
    for code, rows in series.items():
        if len(rows) < 40:
            continue
        for index in range(20, len(rows) - 1):
            date, op, high, low, close, vol, tv = rows[index]
            if tv < MIN_VALUE:
                continue
            prior = rows[index - 20:index]
            prior_high = max(r[2] for r in prior)
            avg_vol = statistics.mean(r[5] for r in prior)
            ranges = [(r[2] - r[3]) / r[4] * 100 for r in prior if r[4] > 0]
            atr_pct = statistics.mean(ranges) if ranges else 0.0
            if close <= prior_high or avg_vol <= 0:
                continue
            vol_mult = vol / avg_vol
            next_open = rows[index + 1][1]
            if not next_open or next_open <= 0:
                continue
            for stop_mult in (1.0, 2.0):
                risk = min(next_open * max(atr_pct, 1.0) / 100 * stop_mult, next_open * 0.06)
                if risk <= 0:
                    continue
                stop = next_open - risk
                for mult in VOL_MULTS:
                    if vol_mult < mult:
                        continue
                    for r_mult in R_TARGETS:
                        for use_regime in (False, True):
                            if use_regime and not regime_up.get(date, False):
                                continue
                            target = next_open + risk * r_mult
                            outcome = None
                            for offset in range(1, min(HOLD_DAYS, len(rows) - index - 1) + 1):
                                bar = rows[index + offset]
                                if bar[3] <= stop:
                                    outcome = (stop / next_open - 1) * 100 - COST
                                    hold = offset
                                    break
                                if bar[2] >= target:
                                    outcome = (target / next_open - 1) * 100 - COST
                                    hold = offset
                                    break
                            if outcome is None:
                                last = rows[min(index + HOLD_DAYS, len(rows) - 1)]
                                outcome = (last[4] / next_open - 1) * 100 - COST
                                hold = min(HOLD_DAYS, len(rows) - index - 1)
                            key = (stop_mult, mult, r_mult, use_regime)
                            results[key].append(outcome)
                            hold_days[key].append(hold)

    print(f"비용 {COST}% · 최대보유 {HOLD_DAYS}일 · 유동성 {MIN_VALUE/1e8:.0f}억\n")
    print(f"{'손절':>5} {'거래량':>6} {'목표R':>6} {'국면':>5} {'표본':>7} {'기대':>9} {'승률':>7} {'보유':>6}")
    for stop_mult in (1.0, 2.0):
        for mult in VOL_MULTS:
            for r_mult in R_TARGETS:
                for use_regime in (False, True):
                    values = results.get((stop_mult, mult, r_mult, use_regime), [])
                    if len(values) < 200:
                        continue
                    avg = sum(values) / len(values)
                    win = sum(1 for v in values if v > 0) / len(values)
                    hold = sum(hold_days[(stop_mult, mult, r_mult, use_regime)]) / len(values)
                    print(f"{stop_mult:>4.0f}xATR {mult:>6.1f} {r_mult:>6.1f} {'상승' if use_regime else '전체':>5}"
                          f" {len(values):>7} {avg:>8.3f}% {win:>6.1%} {hold:>5.1f}일")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
