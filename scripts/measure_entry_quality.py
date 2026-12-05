"""진입 품질 게이트 측정 — '어떤 자리에서 사야 기대값이 올라가는가'.

자료(prompt/learn)의 원칙을 우리 분봉 데이터로 검증한다.
  1) 상대강도: 진입 시점 종목 등락률 − 같은 시각 전 종목 중앙값 (지수 대비 강도)
  2) 거래량 배수: 진입까지 누적 거래량 ÷ 같은 종목 과거 동일시각 누적 중앙값
  3) 고점 근접도: 진입가가 당일 고가 대비 얼마나 아래인지 (추격 여부)
  4) 거래대금 규모: 진입까지 누적 거래대금

청산은 현행 규칙(손절 1.2% / 목표 8% / 90분 상한)으로 고정하고,
진입 조건별 기대값을 비교한다. 비용은 왕복 0.23% 차감.

사용:
    python3 scripts/measure_entry_quality.py
"""
from __future__ import annotations

import os
import statistics
from collections import defaultdict

import psycopg2

ENTRY_TIME = 910
HOLD_CAP_BARS = 90
STOP = 0.012
TARGET = 0.08
COST = 0.23
MIN_VALUE = 5_000_000_000
ATR_MIN, ATR_MAX = 4.75, 10.3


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


def fetch() -> tuple[dict, dict, dict]:
    conn = psycopg2.connect(
        host="127.0.0.1", port=5434,
        dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
        user=os.environ.get("POSTGRES_USER", "stock_user"),
        password=os.environ.get("POSTGRES_PASSWORD", ""),
    )
    cur = conn.cursor()
    cur.execute("""
        select stock_code, trade_date, close_price::float8, trading_value::float8,
               high_price::float8, low_price::float8
        from market_data where close_price > 0
        order by stock_code, trade_date
    """)
    daily: dict[tuple[str, object], tuple[float, float, float, float]] = {}
    for code, date, close, value, high, low in cur.fetchall():
        daily[(str(code), date)] = (close, value or 0.0, high or 0.0, low or 0.0)

    cur.execute("""
        select stock_code, trade_date, time, close_price::float8, volume::float8
        from minute_bars_unified where close_price > 0
        order by stock_code, trade_date, time
    """)
    bars: dict[tuple[str, object], list[tuple[int, float, float]]] = defaultdict(list)
    for code, date, t, price, vol in cur.fetchall():
        bars[(str(code), date)].append((int(str(t)[:4]), price, vol or 0.0))
    conn.close()
    return daily, bars, {}


def payoff(path: list[tuple[int, float, float]], entry_index: int, entry: float) -> float:
    upper = entry * (1 + TARGET)
    lower = entry * (1 - STOP)
    window = path[entry_index + 1: entry_index + 1 + HOLD_CAP_BARS]
    for _, price, _ in window:
        if price >= upper:
            return TARGET * 100 - COST
        if price <= lower:
            return -STOP * 100 - COST
    if not window:
        return 0.0
    return (window[-1][1] / entry - 1) * 100 - COST


def main() -> int:
    load_env()
    daily, bars, _ = fetch()

    prev_close: dict[tuple[str, object], float] = {}
    atr_ratio: dict[tuple[str, object], float] = {}
    dates_by_code: dict[str, list[object]] = defaultdict(list)
    for (code, date) in sorted(daily, key=lambda kv: (kv[0], kv[1])):
        dates_by_code[code].append(date)
    for code, dates in dates_by_code.items():
        prev = None
        window: list[float] = []
        for date in dates:
            close, value, high, low = daily[(code, date)]
            if prev is not None:
                prev_close[(code, date)] = prev
                if high > 0 and low > 0 and prev > 0:
                    window.append((high - low) / prev * 100)
                    if len(window) > 20:
                        window.pop(0)
                    if len(window) >= 5:
                        atr_ratio[(code, date)] = sum(window) / len(window)
            prev = close

    ret_at_entry: dict[tuple[str, object], float] = {}
    entry_price: dict[tuple[str, object], float] = {}
    vol_ratio: dict[tuple[str, object], float] = {}
    off_high: dict[tuple[str, object], float] = {}
    value_at_entry: dict[tuple[str, object], float] = {}
    cum_by_code_time: dict[tuple[str, int], list[float]] = defaultdict(list)

    for (code, date), path in bars.items():
        prev = prev_close.get((code, date))
        if not prev:
            continue
        cum_vol = 0.0
        running_high = 0.0
        entry_index = None
        for index, (t, price, vol) in enumerate(path):
            cum_vol += vol
            running_high = max(running_high, price)
            if entry_index is None and t >= ENTRY_TIME:
                entry_index = index
                entry_price[(code, date)] = price
                ret_at_entry[(code, date)] = (price / prev - 1) * 100
                off_high[(code, date)] = (running_high - price) / running_high * 100 if running_high else 0.0
                value_at_entry[(code, date)] = cum_vol * price
                cum_by_code_time[(code, t)].append(cum_vol)
                break
        if entry_index is None:
            continue

    for (code, date), path in bars.items():
        key = (code, date)
        if key not in entry_price:
            continue
        cum_vol = 0.0
        for t, price, vol in path:
            cum_vol += vol
            if t >= ENTRY_TIME:
                history = cum_by_code_time.get((code, t), [])
                if len(history) >= 3:
                    base = statistics.median(history)
                    if base > 0:
                        vol_ratio[key] = cum_vol / base
                break

    by_date: dict[object, list[float]] = defaultdict(list)
    for key, ret in ret_at_entry.items():
        by_date[key[1]].append(ret)
    median_by_date = {date: statistics.median(rets) for date, rets in by_date.items() if len(rets) >= 5}

    samples = []
    for key, price in entry_price.items():
        code, date = key
        value = daily.get((code, date), (0, 0, 0, 0))[1]
        if value < MIN_VALUE:
            continue
        atr = atr_ratio.get(key)
        if atr is None or not (ATR_MIN <= atr <= ATR_MAX):
            continue
        market = median_by_date.get(date)
        if market is None:
            continue
        path = bars[key]
        index = next(i for i, (t, _, _) in enumerate(path) if t >= ENTRY_TIME)
        result = payoff(path, index, price)
        samples.append({
            "code": code,
            "date": date,
            "rel": ret_at_entry[key] - market,
            "vol_ratio": vol_ratio.get(key),
            "off_high": off_high.get(key, 0.0),
            "value": value_at_entry.get(key, 0.0),
            "ret": result,
        })

    if not samples:
        print("표본 없음")
        return 1

    print(f"표본 {len(samples)}건 · 기간 {min(s['date'] for s in samples)} ~ {max(s['date'] for s in samples)}")
    print(f"청산 고정: 손절 {STOP*100:.1f}% / 목표 {TARGET*100:.0f}% / {HOLD_CAP_BARS}분 · 비용 {COST}%\n")

    def summarize(label: str, subset: list[dict]) -> None:
        if len(subset) < 30:
            print(f"  {label:<28} 표본 부족({len(subset)})")
            return
        avg = sum(s["ret"] for s in subset) / len(subset)
        win = sum(1 for s in subset if s["ret"] > 0) / len(subset)
        print(f"  {label:<28} n={len(subset):>5}  기대 {avg:+.3f}%  승 {win:>5.1%}")

    print("[1] 상대강도 (진입시 종목등락 − 시장중앙값)")
    summarize("시장 대비 강함 (+0.5%p 이상)", [s for s in samples if s["rel"] >= 0.5])
    summarize("시장과 비슷 (−0.5~+0.5)", [s for s in samples if -0.5 < s["rel"] < 0.5])
    summarize("시장 대비 약함 (−0.5%p 이하)", [s for s in samples if s["rel"] <= -0.5])

    print("\n[2] 거래량 배수 (진입까지 누적 ÷ 과거 동일시각 중앙값)")
    summarize("1.5배 이상", [s for s in samples if s["vol_ratio"] and s["vol_ratio"] >= 1.5])
    summarize("0.8~1.5배", [s for s in samples if s["vol_ratio"] and 0.8 <= s["vol_ratio"] < 1.5])
    summarize("0.8배 미만", [s for s in samples if s["vol_ratio"] and s["vol_ratio"] < 0.8])

    print("\n[3] 고점 근접도 (진입가가 당일 고가 대비)")
    summarize("0~0.5% 아래 (고점 추격)", [s for s in samples if s["off_high"] <= 0.5])
    summarize("0.5~2% 아래", [s for s in samples if 0.5 < s["off_high"] <= 2])
    summarize("2% 이상 아래", [s for s in samples if s["off_high"] > 2])

    print("\n[4] 거래대금 규모 (진입까지 누적)")
    big = sorted(samples, key=lambda s: s["value"])
    third = max(len(big) // 3, 1)
    summarize("하위 1/3", big[:third])
    summarize("중간 1/3", big[third:2 * third])
    summarize("상위 1/3", big[2 * third:])

    print("\n[5] 조합: 시장 대비 강함 + 거래량 1.5배 이상")
    summarize("rel≥+0.5 & vol≥1.5", [s for s in samples if s["rel"] >= 0.5 and s["vol_ratio"] and s["vol_ratio"] >= 1.5])
    summarize("rel≥+0.5 & vol<1.0", [s for s in samples if s["rel"] >= 0.5 and s["vol_ratio"] and s["vol_ratio"] < 1.0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
