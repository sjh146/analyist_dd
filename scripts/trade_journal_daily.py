"""매매일지 자동 생성 — 오늘의 매매를 자료(prompt/learn)의 원칙에 비추어 채점한다.

원칙(자료에서 추출)
  P1 손익비 1:3 이상 (손절 대비 목표가 3배 이상)
  P2 주도주: 진입 시점에 시장(중앙값) 대비 강했는가
  P3 거래대금: 실제 돈이 실린 종목인가 (당일 50억 이상)
  P4 추격 금지: 당일 고가 대비 1% 이내에서 사지 않았는가
  P5 손절 준수: 손실이 규칙 손절폭을 크게 넘지 않았는가
  P6 청산 근거: 규칙 기반 청산이었는가 (임의/사고 청산 구분)
  P7 운과 실력 구분: 수익이어도 위반이 있으면 '운'으로 기록

사용:
    python3 scripts/trade_journal_daily.py
    python3 scripts/trade_journal_daily.py --date 2026-12-04
    python3 scripts/trade_journal_daily.py --backfill 5
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import statistics
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta

import psycopg2

TRADER_DB = "/mnt/c/Users/jhshi/trader-agent/journal/trade_journal.sqlite3"
OUT_DIR = "/home/jhshi/analyist_dd/reports/trade_journal"
MIN_VALUE = 5_000_000_000
RULE_STOPS = {"monitor stop", "tick stop", "trailing", "target", "time", "monitor trailing stop"}
CATCH_UP_PCT = 1.0
R_R_MIN = 3.0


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


def pg():
    return psycopg2.connect(
        host="127.0.0.1", port=5434,
        dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
        user=os.environ.get("POSTGRES_USER", "stock_user"),
        password=os.environ.get("POSTGRES_PASSWORD", ""),
    )


def trades_for(day: str) -> list[dict]:
    conn = sqlite3.connect(TRADER_DB)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(
        "select * from trades where substr(ts,1,10)=? order by ts", (day,))]
    conn.close()
    return rows


def entry_context(day: str, entries: list[dict]) -> dict[str, dict]:
    if not entries:
        return {}
    codes = sorted({e["code"] for e in entries})
    conn = pg()
    cur = conn.cursor()
    cur.execute("""
        select stock_code, close_price::float8, trading_value::float8, volume::float8
        from market_data where trade_date = %s
    """, (day,))
    daily = {str(c): (p, v or 0.0, vol or 0.0) for c, p, v, vol in cur.fetchall()}
    cur.execute("select stock_code, high_price::float8 from market_data where trade_date = %s", (day,))
    daily_high = {str(c): h or 0.0 for c, h in cur.fetchall()}
    cur.execute("""
        select distinct on (stock_code) stock_code, close_price::float8
        from market_data where trade_date < %s order by stock_code, trade_date desc
    """, (day,))
    prev = {str(c): p for c, p in cur.fetchall()}
    cur.execute("""
        select stock_code, time, close_price::float8
        from minute_bars_unified where trade_date = %s order by stock_code, time
    """, (day,))
    bars: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for code, t, price in cur.fetchall():
        bars[str(code)].append((int(t), price))

    returns_by_time: dict[int, list[float]] = defaultdict(list)
    for code, path in bars.items():
        base = prev.get(code)
        if not base:
            continue
        for t, price in path:
            returns_by_time[t].append((price / base - 1) * 100)
    market_median = {t: statistics.median(v) for t, v in returns_by_time.items() if len(v) >= 5}

    volume_avg: dict[str, float] = {}
    for code in codes:
        cur.execute("""
            select avg(volume) from (
                select volume from market_data where stock_code = %s and trade_date < %s
                order by trade_date desc limit 20
            ) t
        """, (code, day))
        avg = cur.fetchone()[0]
        volume_avg[code] = float(avg) if avg else 0.0

    daily_returns: dict[str, list[float]] = defaultdict(list)
    cur.execute("""
        select stock_code, trade_date, close_price::float8 from market_data
        where trade_date <= %s order by stock_code, trade_date desc
    """, (day,))
    prev_by_code: dict[str, float] = {}
    for code, d, close in cur.fetchall():
        code = str(code)
        if d == day:
            if code in prev_by_code and prev_by_code[code]:
                daily_returns[code].append(0.0)
            continue
        prev_by_code.setdefault(code, close)
    day_returns: list[float] = []
    for code, base in prev_by_code.items():
        row = daily.get(code)
        if row and base:
            day_returns.append((row[0] / base - 1) * 100)
    market_day = statistics.median(day_returns) if len(day_returns) >= 5 else None

    context: dict[str, dict] = {}
    for entry in entries:
        code = entry["code"]
        stamp = str(entry["ts"])[11:16].replace(":", "")
        entry_time = int(stamp) if stamp.isdigit() else 0
        prev_close = prev.get(code)
        path = bars.get(code, [])
        price = float(entry["price"])
        if (not path or entry_time == 0) and prev_close and market_day is not None:
            row = daily.get(code)
            if row and row[0] > 0:
                context[code] = {
                    "rel_strength": round((row[0] / prev_close - 1) * 100 - market_day, 2),
                    "vol_ratio": None,
                    "off_high": round((daily_high.get(code, 0.0) - price) / daily_high[code] * 100, 2)
                    if daily_high.get(code) else None,
                    "trading_value": row[1],
                    "proxy": True,
                }
            continue
        if not prev_close or not path or entry_time == 0:
            continue
        running_high = 0.0
        matched_time = None
        for t, price in path:
            running_high = max(running_high, price)
            if t >= entry_time:
                matched_time = t
                break
        price = float(entry["price"])
        market = market_median.get(matched_time)
        today_vol = daily.get(code, (0, 0.0, 0.0))[2]
        base_vol = volume_avg.get(code, 0.0)
        context[code] = {
            "rel_strength": round((price / prev_close - 1) * 100 - market, 2) if market is not None else None,
            "vol_ratio": round(today_vol / base_vol, 2) if base_vol > 0 else None,
            "off_high": round((running_high - price) / running_high * 100, 2) if running_high else None,
            "trading_value": daily.get(code, (0, 0.0, 0.0))[1],
        }
    conn.close()
    return context


def evaluate(entry: dict, context: dict) -> tuple[list[str], list[str], list[str]]:
    passed: list[str] = []
    failed: list[str] = []
    stop = entry.get("stop_pct")
    tp = entry.get("tp_pct")
    if stop and tp and stop > 0:
        ratio = tp / stop
        (passed if ratio >= R_R_MIN else failed).append(f"P1 손익비 1:{ratio:.1f}")
    else:
        failed.append("P1 손익비 기록 없음")

    unknown: list[str] = []
    proxy = " (일봉근사)" if context.get("proxy") else ""
    rel = context.get("rel_strength")
    if rel is None:
        unknown.append("P2 자료 없음(분봉/시장 데이터)")
    elif rel >= 0.5:
        passed.append(f"P2 시장 대비 +{rel:.2f}%p{proxy}")
    else:
        failed.append(f"P2 시장 대비 {rel:+.2f}%p (주도주 아님){proxy}")

    value = context.get("trading_value") or 0
    if value <= 0:
        unknown.append("P3 자료 없음(일봉 거래대금)")
    else:
        (passed if value >= MIN_VALUE else failed).append(f"P3 거래대금 {value/1e8:.0f}억")
    vol_ratio = context.get("vol_ratio")
    if vol_ratio is not None:
        (passed if vol_ratio >= 2.0 else failed).append(f"P3b 거래량 20일평균 {vol_ratio:.1f}배")

    off_high = context.get("off_high")
    if off_high is None or off_high < 0:
        unknown.append("P4 자료 없음(진입가가 분봉 범위 밖)")
    elif off_high <= CATCH_UP_PCT:
        failed.append(f"P4 고점 {off_high:.2f}% 아래 (추격)")
    else:
        passed.append(f"P4 고점 {off_high:.2f}% 아래 (추격 아님)")

    exit_reason = str(entry.get("exit_reason") or "")
    if exit_reason in RULE_STOPS or exit_reason.startswith("monitor"):
        passed.append(f"P6 규칙 청산({exit_reason[:20]})")
    else:
        failed.append(f"P6 비규칙 청산({exit_reason[:20] or '기록없음'})")

    pnl = float(entry.get("pnl") or 0.0)
    price = float(entry.get("price") or 0.0)
    ret = (float(entry.get("exit_price") or 0) / price - 1) * 100 if price and entry.get("exit_price") else 0.0
    if stop:
        if ret >= -(stop * 100) - 0.6:
            passed.append(f"P5 손절 준수({ret:+.2f}%)")
        else:
            failed.append(f"P5 손절 초과({ret:+.2f}% vs -{stop*100:.1f}%)")
    return passed, failed, unknown


def is_cancelled(entry: dict) -> bool:
    reason = str(entry.get("exit_reason") or "")
    price = float(entry.get("exit_price") or 0)
    return "cancel" in reason.lower() or (price <= 0 and float(entry.get("pnl") or 0) == 0)


def load_paper(day: str) -> dict | None:
    path = os.path.join("/home/jhshi/analyist_dd/data/state", f"paper_trades_{day}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as handle:
        try:
            return json.load(handle)
        except ValueError:
            return None


def write_report(day: str, rows: list[dict], contexts: dict[str, dict]) -> str:
    os.makedirs(OUT_DIR, exist_ok=True)
    closed = [r for r in rows if r.get("exit_ts")]
    entries = [r for r in rows if r.get("side") == "buy"]
    total = sum(float(r.get("pnl") or 0) for r in closed)

    lines = [f"# 매매일지 {day}", ""]
    lines.append(f"체결 {len(closed)}건 · 실현 {total:+,.0f}원")
    lines.append("")
    lines.append("| 종목 | 진입 | 청산 | 손익 | 손익비 | 상대강도 | 거래량배수 | 고점대비 | 판정 |")
    lines.append("|--|--|--|--|--|--|--|--|--|")
    violations = 0
    cancelled: list[dict] = []
    for entry in entries:
        if is_cancelled(entry):
            cancelled.append(entry)
            continue
        context = contexts.get(entry["code"], {})
        passed, failed, unknown = evaluate(entry, context)
        if failed:
            violations += 1
        verdict = "준수" if not failed else f"위반 {len(failed)}"
        if unknown and not failed:
            verdict = "자료부족"
        lines.append(
            "| {name}({code}) | {p:.0f} | {x:.0f} | {pnl:+.0f} | {rr} | {rel} | {vr} | {oh} | {v} |".format(
                name=(entry.get("name") or "")[:6], code=entry["code"],
                p=float(entry.get("price") or 0), x=float(entry.get("exit_price") or 0),
                pnl=float(entry.get("pnl") or 0),
                rr=f"1:{entry['tp_pct']/entry['stop_pct']:.1f}" if entry.get("stop_pct") and entry.get("tp_pct") else "-",
                rel=f"{context.get('rel_strength'):+.2f}%p" if context.get("rel_strength") is not None else "-",
                vr=f"{context.get('vol_ratio'):.2f}x" if context.get("vol_ratio") else "-",
                oh=f"{context.get('off_high'):.2f}%" if context.get("off_high") is not None else "-",
                v=verdict,
            )
        )
    manual_rows = [r for r in closed if str(r.get("screener") or "") == "manual"]
    if manual_rows:
        lines.append("")
        lines.append("### 수동 보유 청산 (전략 채점 제외)")
        for row in manual_rows:
            lines.append(
                f"- {(row.get('name') or '')[:8]}({row['code']}) {row['qty']}주 "
                f"{float(row.get('pnl') or 0):+,.0f}원 · 진입가 미기록(수동 매수) · "
                f"{str(row.get('exit_reason') or '')[:44]}"
            )

    if cancelled:
        lines.append("")
        lines.append("### 주문 취소(체결 없음) — 채점 제외")
        for entry in cancelled:
            lines.append(f"- {(entry.get('name') or '')[:8]}({entry['code']}) : {str(entry.get('exit_reason') or '')[:40]}")

    lines.append("")
    lines.append("## 원칙 점검")
    for entry in entries:
        if is_cancelled(entry):
            continue
        context = contexts.get(entry["code"], {})
        passed, failed, unknown = evaluate(entry, context)
        if not passed and not failed and not unknown:
            continue
        head = f"### {(entry.get('name') or '')[:8]}({entry['code']})"
        lines.append(head)
        for item in passed:
            lines.append(f"- 통과 {item}")
        for item in failed:
            lines.append(f"- 위반 {item}")
        for item in unknown:
            lines.append(f"- 확인불가 {item}")
        pnl = float(entry.get("pnl") or 0)
        if pnl > 0 and failed:
            lines.append("- 분류 **운**: 수익이지만 원칙 위반이 있어 반복 금지")
        elif pnl <= 0 and not failed:
            lines.append("- 분류 **원칙 준수 손실**: 방식은 옳았으니 반복 허용")
        lines.append("")

    paper = load_paper(day)
    if paper:
        lines.append("## 모의 검증 (신호 기반 · 실제 주문 없음)")
        lines.append(f"- 신호 {paper['signals']}건 (strict {paper['strict']} / near {paper['near']}) · "
                     f"모의체결 {len(paper['trades'])}건 · 비용 {paper['cost_pct']}% · 상한 {paper['hold_cap_min']}분")
        lines.append("")
        lines.append("| 청산규칙 | 건수 | 기대값 | 승률 | 목표 | 손절 | 시간 |")
        lines.append("|--|--|--|--|--|--|--|")
        for name, stat in paper["summary"].items():
            lines.append(f"| {name} | {stat['n']} | {stat['avg']:+.3f}% | {stat['win']:.1%} | "
                         f"{stat['target']} | {stat['stop']} | {stat['time']} |")
        lines.append("")
        if paper["trades"]:
            best = max(paper["trades"], key=lambda t: t["mfe_pct"])
            worst = min(paper["trades"], key=lambda t: t["mae_pct"])
            lines.append(f"- 최대 상승(MFE) {best['mfe_pct']:+.2f}% {best['code']} {best['time']} · "
                         f"최대 하락(MAE) {worst['mae_pct']:+.2f}% {worst['code']} {worst['time']}")
            lines.append("- 손익비: V1 1:1.25(원칙 P1 1:3 미달) · V2 1:3 · V3 1:6.7 — 어느 쪽이 나은지는 V열 비교로 판정")
            lines.append("- 장중 수급(외인·기관)은 T+1만 제공 → P2 판정은 확인불가로 남김")
        lines.append("")

    lines.append("## 감정 기록 (직접 작성)")
    lines.append("- 진입 전/후 느낀 점:")
    lines.append("- 가장 아쉬웠던 순간:")
    lines.append("")
    lines.append("## 다음 거래 개선 1가지")
    lines.append("- ")
    path = os.path.join(OUT_DIR, f"{day}.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--backfill", type=int, default=0)
    args = parser.parse_args()
    load_env()

    days = [args.date]
    if args.backfill:
        base = datetime.fromisoformat(args.date).date()
        days = [(base - timedelta(days=i)).isoformat() for i in range(args.backfill)]

    for day in days:
        rows = trades_for(day)
        if not rows:
            print(f"{day}: 거래 없음")
            continue
        entries = [r for r in rows if r.get("side") == "buy"]
        contexts = entry_context(day, entries)
        path = write_report(day, rows, contexts)
        total = sum(float(r.get("pnl") or 0) for r in rows if r.get("exit_ts"))
        print(f"{day}: 체결 {len([r for r in rows if r.get('exit_ts')])}건 · 실현 {total:+,.0f}원 · {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
