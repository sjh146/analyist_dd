"""돌파 매매 원칙 재현 측정 — '저항 돌파 + 거래량 동반' 진입의 기대값.

자료(돌파매매·주도주·손익비)의 규칙을 그대로 옮겨 측정한다.
  진입: 직전 20거래일 고가(또는 당일 고가)를 넘는 순간, 최근 5분 거래량이 직전 30분 평균의 3배 이상
  손절: 돌파 기준선 아래(또는 진입가 -1.2% 중 가까운 쪽)
  목표: 손절폭의 3배 (손익비 1:3)
  시간: 90분 상한

비교: 같은 표본에서 09:10 고정 진입(현행)의 기대값.

사용:
    python3 scripts/measure_breakout_rule.py
"""
from __future__ import annotations

import os
import statistics
from collections import defaultdict

import psycopg2

COST = 0.23
HOLD_CAP = 90
VOL_SURGE = 3.0
STOP_PCT = 0.012
R_MULT = 3.0
ATR_MIN, ATR_MAX = 4.75, 10.3
MIN_VALUE = 5_000_000_000
ENTRY_WINDOW = (905, 1450)


"""시간 컬럼은 HHMMSS 형식이므로 앞 4자리만 쓴다."""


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


def daily_context(cur) -> tuple[dict, dict, dict]:
    cur.execute("""
        select stock_code, trade_date, high_price::float8, low_price::float8,
               close_price::float8, trading_value::float8
        from market_data where close_price > 0 order by stock_code, trade_date
    """)
    rows = cur.fetchall()
    prev_high20: dict[tuple[str, object], float] = {}
    atr: dict[tuple[str, object], float] = {}
    value: dict[tuple[str, object], float] = {}
    by_code: dict[str, list] = defaultdict(list)
    for code, date, high, low, close, tv in rows:
        by_code[str(code)].append((date, high, low, close, tv or 0.0))
    for code, series in by_code.items():
        highs: list[float] = []
        ranges: list[float] = []
        prev_close = None
        for date, high, low, close, tv in series:
            value[(code, date)] = tv
            if len(highs) >= 20:
                prev_high20[(code, date)] = max(highs[-20:])
            if prev_close and high > 0 and low > 0:
                ranges.append((high - low) / prev_close * 100)
                if len(ranges) > 20:
                    ranges.pop(0)
                if len(ranges) >= 5:
                    atr[(code, date)] = sum(ranges) / len(ranges)
            highs.append(high or 0.0)
            prev_close = close
    return prev_high20, atr, value


def simulate(path, start_index, entry, stop, target) -> float:
    for _, price, _ in path[start_index + 1: start_index + 1 + HOLD_CAP]:
        if price <= stop:
            return (stop / entry - 1) * 100 - COST
        if price >= target:
            return (target / entry - 1) * 100 - COST
    window = path[start_index + 1: start_index + 1 + HOLD_CAP]
    if not window:
        return 0.0
    return (window[-1][1] / entry - 1) * 100 - COST


def main() -> int:
    load_env()
    conn = connect()
    cur = conn.cursor()
    prev_high20, atr, value = daily_context(cur)
    cur.execute("""
        select stock_code, trade_date, time, close_price::float8, volume::float8
        from minute_bars_unified where close_price > 0 and volume is not null and volume > 0
        order by stock_code, trade_date, time
    """)
    bars: dict[tuple[str, object], list[tuple[int, float, float]]] = defaultdict(list)
    for code, date, t, price, vol in cur.fetchall():
        bars[(str(code), date)].append((int(str(t)[:4]), price, vol or 0.0))
    conn.close()

    variants: dict[str, list[float]] = {
        "A 돌파3배/손절1.2%/목표1.5%": [],
        "B 돌파3배/손절1.2%/목표2R": [],
        "C 돌파2배/손절1.2%/목표1.5%": [],
        "D 돌파2배/확인1분/목표1.5%": [],
    }
    breakout_results: list[float] = []
    baseline_results: list[float] = []
    entries = 0
    crossed = 0
    surged = 0

    for (code, date), path in bars.items():
        if len(path) < 120:
            continue
        if value.get((code, date), 0.0) < MIN_VALUE:
            continue
        band = atr.get((code, date))
        if band is None or not (ATR_MIN <= band <= ATR_MAX):
            continue
        level = prev_high20.get((code, date))
        if not level:
            continue

        volumes = [v for _, _, v in path]
        run_high = 0.0
        for index, (t, price, vol) in enumerate(path):
            run_high = max(run_high, price)
            if t < ENTRY_WINDOW[0] or t > ENTRY_WINDOW[1]:
                continue
            if price <= level or index < 40:
                continue
            if price > level * 1.005:
                break
            crossed += 1
            recent = sum(volumes[index - 4: index + 1]) / 5.0
            prior = sum(volumes[:index]) / max(index, 1)
            if prior <= 0:
                continue
            surge = recent / prior
            entry = price
            tight = entry * (1 - STOP_PCT)
            short_target = entry * 1.015
            if surge >= VOL_SURGE:
                variants["A 돌파3배/손절1.2%/목표1.5%"].append(
                    simulate(path, index, entry, tight, short_target))
                variants["B 돌파3배/손절1.2%/목표2R"].append(
                    simulate(path, index, entry, tight, entry + (entry - tight) * 2))
                surged += 1
            if surge >= 2.0:
                variants["C 돌파2배/손절1.2%/목표1.5%"].append(
                    simulate(path, index, entry, tight, short_target))
            if surge >= 2.0 and index + 1 < len(path) and path[index + 1][1] > entry:
                variants["D 돌파2배/확인1분/목표1.5%"].append(
                    simulate(path, index + 1, path[index + 1][1],
                             path[index + 1][1] * (1 - STOP_PCT),
                             path[index + 1][1] * 1.015))
            break
            entry = price
            stop = min(level * 0.997, entry * (1 - STOP_PCT))
            if stop >= entry:
                continue
            target = entry + (entry - stop) * R_MULT
            breakout_results.append(simulate(path, index, entry, stop, target))
            entries += 1
            break

        base_index = next((i for i, (t, _, _) in enumerate(path) if t >= 910), None)
        if base_index is None:
            continue
        base_entry = path[base_index][1]
        baseline_results.append(
            simulate(path, base_index, base_entry, base_entry * (1 - STOP_PCT), base_entry * 1.08)
        )

    def report(label: str, values: list[float]) -> None:
        if not values:
            print(f"  {label}: 표본 없음")
            return
        avg = sum(values) / len(values)
        win = sum(1 for v in values if v > 0) / len(values)
        big_win = sum(1 for v in values if v >= 2.0) / len(values)
        print(f"  {label:<26} n={len(values):>5}  기대 {avg:+.3f}%  승 {win:>5.1%}  +2%이상 {big_win:>5.1%}")

    print(f"측정 {len(baseline_results)}종목일 · 20일고가 돌파 {crossed}회 · 그중 거래량3배 {surged}회 · 진입 {entries}건 · 비용 {COST}%\n")
    for label, values in variants.items():
        report(label, values)
    report("09:10 고정 (1.2%/8%)", baseline_results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
