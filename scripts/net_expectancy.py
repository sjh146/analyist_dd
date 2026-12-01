"""거래 저널 read-only 분석: gross → net 기대값 산출.

저널 fees 컬럼이 전건 0 이라 기대값이 gross 로 계산되고 있다(2026-11-28 발견, 미수정).
이 스크립트는 저널을 **수정하지 않고** 표준 요율로 비용을 재구성해 net 을 낸다.

요율(2026 한국 주식 현실 기준, 왕복 0.18%):
  매수 수수료 0.015%  +  매도 수수료 0.015%  +  매도 거래세 0.150%  = 0.180%

사용:
  /usr/bin/python3 scripts/net_expectancy.py            # 요약
  /usr/bin/python3 scripts/net_expectancy.py --json     # 원본 JSON
  /usr/bin/python3 scripts/net_expectancy.py --since 2026-11-20
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime

LOG = logging.getLogger("net_expectancy")

JOURNAL = "/mnt/c/Users/jhshi/analyist_dd/trader-agent/journal/trade_journal.sqlite3"
OUT = "/home/jhshi/analyist_dd/data/reports/net_expectancy.json"

BUY_FEE = 0.00015
SELL_FEE = 0.00015
SELL_TAX = 0.0015


def open_copy(path: str) -> tuple[sqlite3.Connection, str]:
    tmp = tempfile.mkdtemp(prefix="journal_net_")
    base = os.path.basename(path)
    for suffix in ("", "-wal", "-shm"):
        src = path + suffix
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(tmp, base + suffix))
    conn = sqlite3.connect(os.path.join(tmp, base))
    conn.row_factory = sqlite3.Row
    return conn, tmp


def fees_for(qty: float, entry: float, exit_price: float, exit_reason: str | None = None) -> float:
    reason = (exit_reason or "").lower()
    if any(tag in reason for tag in ("unfilled", "never filled", "never a position", "cancelled unfilled")):
        return 0.0
    buy = qty * entry
    sell = qty * exit_price
    return buy * BUY_FEE + sell * (SELL_FEE + SELL_TAX)


def atr_band(atr: float | None) -> str:
    if atr is None:
        return "unknown"
    pct = atr * 100.0 if atr <= 1.0 else atr
    if pct < 3.0:
        return "lt3"
    if pct < 5.0:
        return "3to5"
    if pct < 7.0:
        return "5to7"
    return "ge7"


def summarize(rows: list[dict]) -> dict:
    gross = sum(r["pnl"] for r in rows)
    fees = sum(r["fees"] for r in rows)
    net = gross - fees
    n = len(rows)
    wins_net = sum(1 for r in rows if r["pnl_net"] > 0)
    return {
        "n": n,
        "gross_pnl": round(gross, 0),
        "fees": round(fees, 0),
        "net_pnl": round(net, 0),
        "gross_per_trade": round(gross / n, 1) if n else 0.0,
        "net_per_trade": round(net / n, 1) if n else 0.0,
        "fee_share_of_gross": round(100.0 * fees / gross, 1) if gross else None,
        "win_rate_net": round(100.0 * wins_net / n, 1) if n else 0.0,
    }


def build(since: str | None) -> dict:
    conn, tmp = open_copy(JOURNAL)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(trades)")}
        q = "SELECT * FROM trades WHERE CAST(COALESCE(exit_price,0) AS REAL) > 0"
        params: tuple = ()
        if since:
            q += " AND ts >= ?"
            params = (since,)
        q += " ORDER BY ts"
        rows: list[dict] = []
        for r in conn.execute(q, params):
            d = dict(r)
            try:
                algo = json.loads(d.get("algo_json") or "{}")
            except json.JSONDecodeError as exc:
                LOG.warning("algo_json 파싱 실패 code=%s: %s", d.get("code"), exc)
                algo = {}
            cand = algo.get("candidate") or {}
            qty = float(d.get("qty") or 0)
            entry = float(d.get("price") or 0)
            exit_price = float(d.get("exit_price") or 0)
            pnl = float(d.get("pnl") or 0)
            fee = fees_for(qty, entry, exit_price, str(d.get("exit_reason") or ""))
            atr_raw = cand.get("atr_pct")
            rows.append(
                {
                    "ts": str(d.get("ts"))[:16],
                    "code": d.get("code"),
                    "name": d.get("name"),
                    "qty": qty,
                    "entry": entry,
                    "exit": exit_price,
                    "pnl": pnl,
                    "fees": fee,
                    "pnl_net": pnl - fee,
                    "exit_reason": d.get("exit_reason"),
                    "atr_band": atr_band(float(atr_raw) if atr_raw is not None else None),
                    "atr_pct": atr_raw,
                    "stop_pct": d.get("stop_pct"),
                }
            )
        by_band: dict[str, dict] = {}
        for band in sorted({r["atr_band"] for r in rows}):
            by_band[band] = summarize([r for r in rows if r["atr_band"] == band])
        by_reason: dict[str, dict] = {}
        for reason in sorted({str(r["exit_reason"]) for r in rows}):
            by_reason[reason] = summarize([r for r in rows if str(r["exit_reason"]) == reason])
        by_day: dict[str, dict] = {}
        for day in sorted({r["ts"][:10] for r in rows}):
            by_day[day] = summarize([r for r in rows if r["ts"][:10] == day])
        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "journal": JOURNAL,
            "fee_model": {
                "buy": BUY_FEE,
                "sell": SELL_FEE,
                "tax": SELL_TAX,
                "round_trip": BUY_FEE + SELL_FEE + SELL_TAX,
            },
            "journal_has_fees_column": "fees" in cols,
            "journal_fees_populated": sum(1 for r in rows if r["fees"]) > 0,
            "since": since,
            "total": summarize(rows),
            "by_atr_band": by_band,
            "by_exit_reason": by_reason,
            "by_day": by_day,
        }
    finally:
        conn.close()
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    data = build(args.since)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    t = data["total"]
    print(f"저널: {data['journal']}  (fees 컬럼={'있음' if data['journal_has_fees_column'] else '없음'}, 값={'있음' if data['journal_fees_populated'] else '전건 0'})")
    print(f"기준: {'전체' if not args.since else args.since + ' 이후'}  ·  왕복요율 {data['fee_model']['round_trip']*100:.3f}%")
    print()
    print(f"  건수      {t['n']}")
    print(f"  gross     {t['gross_pnl']:+,.0f}원  (건당 {t['gross_per_trade']:+,.1f})")
    print(f"  비용      {-t['fees']:+,.0f}원")
    print(f"  **net**   {t['net_pnl']:+,.0f}원  (건당 **{t['net_per_trade']:+,.1f}**)")
    print(f"  승률(net) {t['win_rate_net']:.1f}%")
    if t["fee_share_of_gross"] is not None:
        print(f"  비용/gross {t['fee_share_of_gross']:+.1f}%")
    print()
    print("  ATR 구간별 (net):")
    for band, s in data["by_atr_band"].items():
        print(f"    {band:9} n={s['n']:3}  net {s['net_pnl']:+8,.0f}  건당 {s['net_per_trade']:+7,.1f}  승률 {s['win_rate_net']:5.1f}%")
    print()
    print("  청산사유별 (net):")
    for reason, s in data["by_exit_reason"].items():
        print(f"    {reason:26} n={s['n']:3}  건당 {s['net_per_trade']:+7,.1f}  승률 {s['win_rate_net']:5.1f}%")
    print()
    print("  일자별 (net):")
    for day, s in list(data["by_day"].items())[-8:]:
        print(f"    {day}  n={s['n']:2}  net {s['net_pnl']:+8,.0f}  건당 {s['net_per_trade']:+7,.1f}")
    print(f"\n  저장: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
