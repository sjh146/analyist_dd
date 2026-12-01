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


SNAPSHOT = "/home/jhshi/analyist_dd/data/reports/candidate_snapshot.jsonl"

LIQ_BANDS = (
    (10e8, "lt10eok"),
    (30e8, "10-30eok"),
    (50e8, "30-50eok"),
    (100e8, "50-100eok"),
    (300e8, "100-300eok"),
    (float("inf"), "ge300eok"),
)

PROB_BANDS = (
    (0.40, "p<40"),
    (0.50, "40-50"),
    (0.60, "50-60"),
    (0.70, "60-70"),
    (float("inf"), "p>=70"),
)


def liq_band(tv: float | None) -> str:
    if tv is None or tv <= 0:
        return "unknown"
    for edge, name in LIQ_BANDS:
        if tv < edge:
            return name
    return "ge300eok"


def prob_band(p: float | None) -> str:
    if p is None:
        return "unknown"
    pct = p * 100.0 if p <= 1.0 else p
    for edge, name in PROB_BANDS:
        if pct < edge:
            return name
    return "p>=70"


def _to_float(value, field: str, code: str) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        LOG.warning("스냅샷 숫자 변환 실패 code=%s field=%s value=%r: %s", code, field, value, exc)
        return None


def load_snapshot() -> dict[str, list[tuple[str, float | None, float | None]]]:
    """종목별 [(feed_date, trading_value, model_prob)] 를 날짜 오름차순으로."""
    series: dict[str, list[tuple[str, float | None, float | None]]] = {}
    if not os.path.exists(SNAPSHOT):
        LOG.warning("후보 스냅샷 없음: %s (유동성 축은 비게 된다)", SNAPSHOT)
        return series
    with open(SNAPSHOT, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError as exc:
                LOG.warning("스냅샷 손상 행: %s", exc)
                continue
            code = str(d.get("stock_code") or "")
            if not code:
                continue
            date = str(d.get("feed_date") or d.get("signal_date") or d.get("generated_at") or "")[:10]
            if not date:
                continue
            tv = _to_float(d.get("trading_value"), "trading_value", code)
            prob = _to_float(d.get("model_prob"), "model_prob", code)
            if prob is None:
                prob = _to_float(d.get("ml_prob"), "ml_prob", code)
            series.setdefault(code, []).append((date, tv, prob))
    for code in series:
        series[code].sort(key=lambda x: x[0])
    return series


def lookup_asof(series: dict[str, list[tuple[str, float | None, float | None]]], code: str, trade_date: str):
    """거래일 이전(포함) 가장 최근 발행 스냅샷을 반환. 없으면 (None, None, None)."""
    rows = series.get(str(code)) or []
    best = None
    for date, tv, prob in rows:
        if date <= trade_date:
            best = (date, tv, prob)
        else:
            break
    if best is None:
        return (None, None, None)
    return best


def build(since: str | None) -> dict:
    conn, tmp = open_copy(JOURNAL)
    snapshot = load_snapshot()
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
            snap_date, snap_tv, snap_prob = lookup_asof(snapshot, d.get("code"), str(d.get("ts"))[:10])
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
                    "tv": snap_tv,
                    "tv_date": snap_date,
                    "liq_band": liq_band(snap_tv),
                    "model_prob": snap_prob,
                    "prob_band": prob_band(snap_prob),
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
        by_liquidity: dict[str, dict] = {}
        for band in sorted({r["liq_band"] for r in rows}):
            by_liquidity[band] = summarize([r for r in rows if r["liq_band"] == band])
        by_prob: dict[str, dict] = {}
        for band in sorted({r["prob_band"] for r in rows}):
            by_prob[band] = summarize([r for r in rows if r["prob_band"] == band])
        matched = sum(1 for r in rows if r["tv"] is not None)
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
            "snapshot_coverage": {
                "trades": len(rows),
                "matched_liquidity": matched,
                "matched_pct": round(100.0 * matched / len(rows), 1) if rows else 0.0,
                "snapshot_codes": len(snapshot),
            },
            "total": summarize(rows),
            "by_atr_band": by_band,
            "by_exit_reason": by_reason,
            "by_day": by_day,
            "by_liquidity": by_liquidity,
            "by_prob": by_prob,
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
    cov = data["snapshot_coverage"]
    print()
    print(f"  유동성 구간별 (net) — 스냅샷 매칭 {cov['matched_liquidity']}/{cov['trades']}건 ({cov['matched_pct']}%)")
    for band, s in data["by_liquidity"].items():
        print(f"    {band:10} n={s['n']:3}  net {s['net_pnl']:+8,.0f}  건당 {s['net_per_trade']:+7,.1f}  승률 {s['win_rate_net']:5.1f}%")
    print()
    print("  모델확률 구간별 (net):")
    for band, s in data["by_prob"].items():
        print(f"    {band:10} n={s['n']:3}  net {s['net_pnl']:+8,.0f}  건당 {s['net_per_trade']:+7,.1f}  승률 {s['win_rate_net']:5.1f}%")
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
