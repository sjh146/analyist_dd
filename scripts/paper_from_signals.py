"""신호를 '실제로 매매했다고 가정'하고 모의 체결·손익을 계산한다.

돌파 신호(breakout_signals_rt.jsonl / breakout_near_rt.jsonl)를 읽어
분봉 경로에 세 가지 청산 규칙을 각각 대보고 결과를 남긴다.

  V1 현행     손절 -1.2% / 목표 +1.5% / 90분   (짧은 스캘핑)
  V2 원칙     손절 -1.2% / 목표 +3.6% / 90분   (learn P1 손익비 1:3)
  V3 라이브   손절 -1.2% / 목표 +8.0% / 90분   (현 config_live 조합)

체결은 신호 다음 분봉 시가로 가정하고, 비용은 왕복 0.23% 차감.
결과는 data/state/paper_trades_<날짜>.json 에 저장하고, 매매일지가 이 파일을 읽어
'모의 검증' 절을 만든다.

사용:
    python3 scripts/paper_from_signals.py --date 2026-12-08
    python3 scripts/paper_from_signals.py --backfill 5
"""
from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import psycopg2

SIGNAL_FILES = {
    "strict": "/mnt/c/Users/jhshi/trader-agent/breakout_signals_rt.jsonl",
    "near": "/mnt/c/Users/jhshi/trader-agent/breakout_near_rt.jsonl",
}
VARIANTS = {
    "V1_현행": {"stop": 1.2, "target": 1.5},
    "V2_원칙1대3": {"stop": 1.2, "target": 3.6},
    "V3_라이브": {"stop": 1.2, "target": 8.0},
}
COST = 0.23
HOLD_CAP = 90
OUT_DIR = Path("/home/jhshi/analyist_dd/data/state")


def load_env(path: str = "/home/jhshi/analyist_dd/.env") -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text or text.startswith("#") or "=" not in text:
                continue
            key, value = text.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def connect():
    return psycopg2.connect(
        host="127.0.0.1", port=5434,
        dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
        user=os.environ.get("POSTGRES_USER", "stock_user"),
        password=os.environ.get("POSTGRES_PASSWORD", ""),
    )


def _parse(text: str) -> dict | None:
    try:
        return json.loads(text)
    except ValueError:
        return None


def load_signals(day: str) -> list[dict]:
    rows: list[dict] = []
    for tier, path in SIGNAL_FILES.items():
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                text = line.strip()
                if not text:
                    continue
                row = _parse(text)
                if row is None:
                    continue
                stamp = datetime.fromtimestamp(float(row.get("ts") or 0))
                if stamp.strftime("%Y-%m-%d") != day:
                    continue
                row["tier"] = row.get("tier") or tier
                row["hhmm"] = stamp.strftime("%H%M")
                rows.append(row)
    rows.sort(key=lambda r: (r["hhmm"], r["code"]))
    return rows


def simulate(bars: list[tuple], signal: dict) -> dict | None:
    entry_idx = next((i for i, bar in enumerate(bars) if bar[0] > int(signal["hhmm"])), None)
    if entry_idx is None:
        return None
    entry = bars[entry_idx][3]
    if not entry or entry <= 0:
        return None
    window = [bar for bar in bars[entry_idx:entry_idx + HOLD_CAP] if bar[3]]
    if not window:
        return None
    best = max(bar[1] for bar in window)
    worst = min(bar[2] for bar in window)
    out: dict = {
        "code": signal["code"],
        "time": signal["hhmm"],
        "tier": signal.get("tier"),
        "entry": round(entry, 2),
        "vol_surge": signal.get("vol_surge"),
        "mfe_pct": round((best / entry - 1) * 100, 2),
        "mae_pct": round((worst / entry - 1) * 100, 2),
        "variants": {},
    }
    for name, cfg in VARIANTS.items():
        stop = entry * (1 - cfg["stop"] / 100)
        target = entry * (1 + cfg["target"] / 100)
        ret = None
        reason = "시간(90분)"
        for _, high, low, close in window:
            if low <= stop:
                ret, reason = (stop / entry - 1) * 100 - COST, "손절"
                break
            if high >= target:
                ret, reason = (target / entry - 1) * 100 - COST, "목표"
                break
        if ret is None:
            last = window[-1][3] if window else entry
            ret = (last / entry - 1) * 100 - COST
        out["variants"][name] = {"ret": round(ret, 3), "reason": reason}
    return out


def summarise(trades: list[dict]) -> dict:
    summary: dict = {}
    for name in VARIANTS:
        rets = [t["variants"][name]["ret"] for t in trades]
        if not rets:
            summary[name] = {"n": 0, "avg": 0.0, "win": 0.0, "target": 0, "stop": 0, "time": 0}
            continue
        summary[name] = {
            "n": len(rets),
            "avg": round(sum(rets) / len(rets), 3),
            "win": round(sum(1 for r in rets if r > 0) / len(rets), 3),
            "target": sum(1 for t in trades if t["variants"][name]["reason"] == "목표"),
            "stop": sum(1 for t in trades if t["variants"][name]["reason"] == "손절"),
            "time": sum(1 for t in trades if t["variants"][name]["reason"].startswith("시간")),
        }
    return summary


def run_day(day: str, conn) -> dict | None:
    signals = load_signals(day)
    if not signals:
        return None
    cur = conn.cursor()
    by_code: dict[str, list[tuple]] = defaultdict(list)
    for code in {s["code"] for s in signals}:
        cur.execute("""
            select time,
                   coalesce(high_price, close_price)::float8,
                   coalesce(low_price, close_price)::float8,
                   close_price::float8
            from minute_bars_unified
            where stock_code=%s and trade_date=%s and close_price is not null
            order by time
        """, (code, day))
        by_code[code] = [(int(str(t)[:4]), hi, lo, cl) for t, hi, lo, cl in cur.fetchall()]
    trades = []
    skipped = 0
    for signal in signals:
        bars = by_code.get(signal["code"]) or []
        trade = simulate(bars, signal) if bars else None
        if trade is None:
            skipped += 1
            continue
        trades.append(trade)
    payload = {
        "date": day,
        "signals": len(signals),
        "strict": sum(1 for s in signals if s.get("tier") == "strict"),
        "near": sum(1 for s in signals if s.get("tier") == "near"),
        "trades": trades,
        "skipped": skipped,
        "summary": summarise(trades),
        "cost_pct": COST,
        "hold_cap_min": HOLD_CAP,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"paper_trades_{day}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--backfill", type=int, default=0)
    args = parser.parse_args()
    load_env()
    conn = connect()
    days = [args.date]
    if args.backfill > 0:
        cur = conn.cursor()
        cur.execute("""select distinct trade_date::text from minute_bars_unified
                       order by 1 desc limit %s""", (args.backfill,))
        days = [row[0] for row in cur.fetchall()]
    for day in days:
        payload = run_day(day, conn)
        if payload is None:
            print(f"{day}: 신호 없음")
            continue
        print(f"{day}: 신호 {payload['signals']}건(strict {payload['strict']}) · "
              f"모의체결 {len(payload['trades'])}건 · 채점불가 {payload['skipped']}건")
        for name, stat in payload["summary"].items():
            print(f"  {name:12s} n={stat['n']:3d} 기대 {stat['avg']:+.3f}% 승 {stat['win']:.1%} "
                  f"(목표 {stat['target']} · 손절 {stat['stop']} · 시간 {stat['time']})")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
