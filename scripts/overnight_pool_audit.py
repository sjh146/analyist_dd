#!/usr/bin/env python3
"""오버나이트 모멘텀(R004) 모집단 분해 — 상품유형·가격대·연도별로 엣지가 남는지 910일로 재측정한다.

WHY(ASK010): 포워드 원장(scripts/overnight_forward_test.py)은 5만원 슬리브라서 1주도 못 사는
고가주를 선별할 수 없고, ETF/ETN 은 거래세가 없어 0.18% 비용 모델이 틀리며 레버리지 상품은
오버나이트 동역학이 다르다. 그 두 제약을 걸어도 엣지가 남는지를 **결과를 보기 전에** 확인해야
"제약이 엣지를 만든 것"인지 "엣지가 원래 그 부분표본에 있던 것"인지 구분된다.

입력: market_data 일봉(읽기 전용) + stocks.instrument_type.
규칙: R004 와 동일 — 종가>=1,000 · 거래대금>=50억 · D 등락률 +3.45%~+25% · 청산 D+1 시가 ·
      비용 왕복 0.18%. D+1 봉은 overnight_backtest.py 와 같이 종목별 다음 행(lead)을 쓴다.
출력: (상품유형 × 가격대) 표 + 보통주·가격대별 연도 안정성.
"""
from __future__ import annotations

import argparse
import math
import os
import statistics
import sys
from datetime import date

import psycopg2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from entry_rule_backtest import get_conn

MIN_CLOSE = 1000.0
MIN_TV = 5_000_000_000.0
CHG_LOW = 0.0345
CHG_HIGH = 0.25
COST = 0.0018
BUDGET_KRW = 50_000.0
DEFAULT_START = date(2023, 1, 1)
DEFAULT_END = date(2026, 9, 23)


def fetch_labels(conn, start: date, end: date) -> list[tuple]:
    """(연도, 상품유형, 종가, 직전종가, 다음날시가, 거래대금) 행을 뽑는다(종목별 창)."""
    cur = conn.cursor()
    cur.execute(
        "select extract(year from m.trade_date)::int, coalesce(s.instrument_type, 'UNKNOWN'), "
        "       m.close_price, lag(m.close_price) over w, lead(m.open_price) over w, m.trading_value "
        "from market_data m left join stocks s on s.stock_code = m.stock_code "
        "where m.trade_date between %s and %s "
        "window w as (partition by m.stock_code order by m.trade_date)",
        (start.isoformat(), end.isoformat()),
    )
    rows = cur.fetchall()
    cur.close()
    return rows


def eligible(row: tuple) -> dict | None:
    year, itype, close_px, prev_px, next_open, tv = row
    if close_px is None or prev_px is None or next_open is None or tv is None:
        return None
    close_px = float(close_px)
    prev_px = float(prev_px)
    if prev_px <= 0 or close_px < MIN_CLOSE or float(tv) < MIN_TV:
        return None
    chg = close_px / prev_px - 1.0
    if chg < CHG_LOW or chg >= CHG_HIGH:
        return None
    return {
        "year": int(year),
        "itype": str(itype),
        "close": close_px,
        "ret": float(next_open) * (1.0 - COST) / close_px - 1.0,
        "band": "le50k" if close_px <= BUDGET_KRW else "gt50k",
    }


def stats(values: list[float]) -> dict:
    """평균·표준편차·t (표본 0/1건도 안전)."""
    n = len(values)
    if n == 0:
        return {"n": 0, "avg": None, "t": None, "win": None}
    avg = statistics.fmean(values)
    sd = statistics.pstdev(values) if n > 1 else 0.0
    return {
        "n": n,
        "avg": avg,
        "t": avg / (sd / math.sqrt(n)) if sd > 0 else None,
        "win": sum(1 for v in values if v > 0) / n,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="R004 모집단 분해(상품유형·가격대·연도)")
    parser.add_argument("--start", default=DEFAULT_START.isoformat())
    parser.add_argument("--end", default=DEFAULT_END.isoformat())
    args = parser.parse_args(argv)

    conn = get_conn()
    try:
        rows = fetch_labels(conn, date.fromisoformat(args.start), date.fromisoformat(args.end))
    except psycopg2.Error as exc:
        print(f"[pool] DB 오류: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()

    groups: dict[tuple[str, str], list[float]] = {}
    by_year: dict[int, list[float]] = {}
    for raw in rows:
        item = eligible(raw)
        if item is None:
            continue
        groups.setdefault((item["itype"], item["band"]), []).append(item["ret"])
        if item["itype"] in ("STOCK", "UNKNOWN") and item["band"] == "le50k":
            by_year.setdefault(item["year"], []).append(item["ret"])

    print(f"구간 {args.start}~{args.end} · 비용 왕복 {COST * 100:.2f}% · 예산 {BUDGET_KRW:,.0f}원")
    print(f"{'유형':<8}{'가격대':<8}{'n':>9}{'평균ret%':>11}{'t':>8}{'승률%':>8}")
    for key in sorted(groups):
        s = stats(groups[key])
        print(
            f"{key[0]:<8}{key[1]:<8}{s['n']:>9,}{s['avg'] * 100:>11.4f}"
            f"{(s['t'] if s['t'] is not None else 0):>8.2f}{s['win'] * 100:>8.1f}"
        )
    print("보통주·5만원이하 연도 안정성")
    for year in sorted(by_year):
        s = stats(by_year[year])
        print(
            f"  {year} n={s['n']:>7,} 평균={s['avg'] * 100:+.4f}% "
            f"t={(s['t'] if s['t'] is not None else 0):+.2f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
