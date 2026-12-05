"""돌파 신호 채점 — 신호 시각 이후 분봉 경로에 목표/손절/시간 규칙을 대본다.

trader-agent 가 남기는 breakout_signals.jsonl(신호만 기록)을 읽어
  목표 +1.5% / 손절 -1.2% / 90분 상한
으로 결과를 계산한다. 비용 왕복 0.23% 차감.

사용:
    python3 scripts/score_breakout_signals.py
    python3 scripts/score_breakout_signals.py --path /mnt/c/Users/jhshi/trader-agent/breakout_signals.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from datetime import datetime

import psycopg2

COST = 0.23
HOLD_CAP = 90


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


def _parse_line(line: str) -> dict | None:
    text = line.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def connect():
    return psycopg2.connect(
        host="127.0.0.1", port=5434,
        dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
        user=os.environ.get("POSTGRES_USER", "stock_user"),
        password=os.environ.get("POSTGRES_PASSWORD", ""),
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", default="/mnt/c/Users/jhshi/trader-agent/breakout_signals.jsonl")
    args = parser.parse_args()
    load_env()

    if not os.path.exists(args.path):
        print(f"신호 파일 없음: {args.path}")
        return 0
    signals = []
    with open(args.path, encoding="utf-8") as handle:
        for line in handle:
            parsed = _parse_line(line)
            if parsed is not None:
                signals.append(parsed)
    if not signals:
        print("신호 0건")
        return 0

    by_key: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for sig in signals:
        stamp = datetime.fromtimestamp(float(sig["ts"]))
        by_key[(sig["code"], stamp.strftime("%Y-%m-%d"))].append({**sig, "hhmm": stamp.strftime("%H%M")})

    conn = connect()
    cur = conn.cursor()
    results = []
    for (code, day), rows in by_key.items():
        cur.execute("""
            select time, high_price::float8, low_price::float8, close_price::float8
            from minute_bars_unified where stock_code=%s and trade_date=%s
            order by time
        """, (code, day))
        path = [(int(str(t)[:4]), hi, lo, cl) for t, hi, lo, cl in cur.fetchall()]
        if not path:
            continue
        for sig in rows:
            entry = float(sig["price"])
            stop = entry * (1 - float(sig.get("stop_pct", 0.012)))
            target = entry * (1 + float(sig.get("target_pct", 1.5)) / 100)
            start = next((i for i, bar in enumerate(path) if bar[0] >= int(sig["hhmm"])), None)
            if start is None:
                continue
            outcome = None
            for _, hi, lo, cl in path[start:start + HOLD_CAP]:
                if lo <= stop:
                    outcome = (stop / entry - 1) * 100 - COST
                    break
                if hi >= target:
                    outcome = (target / entry - 1) * 100 - COST
                    break
            if outcome is None:
                window = path[start:start + HOLD_CAP]
                outcome = (window[-1][3] / entry - 1) * 100 - COST if window else 0.0
            results.append({"code": code, "day": day, "time": sig["hhmm"], "ret": outcome,
                            "surge": sig.get("vol_surge")})
    conn.close()

    if not results:
        print("채점 가능한 신호 없음(분봉 없음)")
        return 0
    avg = sum(r["ret"] for r in results) / len(results)
    win = sum(1 for r in results if r["ret"] > 0) / len(results)
    print(f"신호 {len(results)}건 · 기대 {avg:+.3f}% · 승률 {win:.1%} · 비용 {COST}% · 상한 {HOLD_CAP}분")
    for row in sorted(results, key=lambda r: r["day"]):
        print(f"  {row['day']} {row['time']} {row['code']} {row['ret']:+.2f}% (거래량 x{row.get('surge')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
