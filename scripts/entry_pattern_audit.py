#!/usr/bin/env python3
"""entry_pattern_audit — 실주문 진입 4축 감사(진입가·시가·시각·직전 1분 방향).

ASK006/ASK007 대응: 게이트웨이가 제기한 규칙 후보 3개를 **실측 저널**로 검증한다.
측정만 하며 config_live.json·trader_core 는 건드리지 않는다(장중 금지 규칙).

축
  1) fill_vs_ref   : 체결가 / 신호시점 reference_price - 1  (트리거 대비 체결 괴리)
  2) fill_vs_open  : 체결가 / 당일 시가 - 1                  (후보 ① 진입가 >= 시가)
  3) entry hhmm    : 09:30 이전/이후                          (후보 ② 09:30 이후)
  4) pre1m_dir     : 진입 직전 1분 종가 방향                  (후보 ③ 방향 양수)
  5) outcome       : 저널 pnl(비용 차감 후) · 보유초 · 청산사유

사용
  python3 scripts/entry_pattern_audit.py audit --from 2026-11-18 --to 2026-12-02
  python3 scripts/entry_pattern_audit.py window --from 2026-11-24 --to 2026-12-02
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

JOURNAL = os.environ.get(
    "TRADER_JOURNAL",
    "/mnt/c/Users/jhshi/trader-agent/journal/trade_journal.sqlite3",
)
PG_CONTAINER = os.environ.get("AUDIT_PG_CONTAINER", "stock_postgres")
PG_USER = os.environ.get("AUDIT_PG_USER", "stock_user")
PG_DB = os.environ.get("AUDIT_PG_DB", "stock_trading")
OUT_DIR = os.path.join(REPO, "data", "reports")


def psql_rows(sql: str) -> list[list[str]]:
    """docker exec psql -tA 로 행을 가져온다(호스트 psql 미설치 환경 대응)."""
    out = subprocess.run(
        ["docker", "exec", PG_CONTAINER, "psql", "-U", PG_USER, "-d", PG_DB, "-tAF", "|", "-c", sql],
        capture_output=True, text=True, timeout=180,
    )
    if out.returncode != 0:
        raise RuntimeError(f"psql rc={out.returncode}: {out.stderr.strip()[:300]}")
    return [ln.split("|") for ln in out.stdout.strip().splitlines() if ln.strip()]


def copy_journal() -> str:
    """WAL 활성 저널을 임시 디렉터리로 복사한다(drvfs ro 직접 열기 실패 회피)."""
    tmpdir = tempfile.mkdtemp(prefix="entry_audit_")
    for suffix in ("", "-wal", "-shm"):
        src = JOURNAL + suffix
        if os.path.exists(src):
            shutil.copyfile(src, os.path.join(tmpdir, os.path.basename(JOURNAL) + suffix))
    return os.path.join(tmpdir, os.path.basename(JOURNAL))


def load_entries(db_path: str, dfrom: str, dto: str, screener: str) -> list[dict]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    rows = []
    for r in conn.execute(
        """select id, ts, code, name, qty, price, order_type, algo_json, screener,
                  exit_ts, exit_price, exit_reason, pnl, fees
             from trades
            where side='buy' and ts >= ? and substr(ts,1,10) <= ?
            order by ts""",
        (dfrom, dto),
    ):
        d = dict(r)
        if screener and d.get("screener") != screener:
            continue
        if str(d.get("exit_reason") or "").startswith("unfilled:"):
            continue
        algo = json.loads(d.get("algo_json") or "{}")
        d["reference_price"] = algo.get("reference_price")
        d["reference_source"] = algo.get("reference_source")
        d["trigger_price"] = algo.get("trigger_price")
        d["price_source"] = algo.get("price_source")
        d["candidate"] = algo.get("candidate") or {}
        d["entry_window"] = algo.get("entry_window")
        d["date"] = d["ts"][:10]
        d["hhmm"] = int(d["ts"][11:13]) * 60 + int(d["ts"][14:16])
        rows.append(d)
    conn.close()
    return rows


def daily_ohlc(codes: set[str], dfrom: str, dto: str) -> dict[tuple[str, str], dict]:
    """일봉 OHLC — DB 조회 후 직전 거래일 종가(prev_close)를 날짜별로 붙인다."""
    out: dict[tuple[str, str], dict] = {}
    closes_by_code: dict[str, list[tuple[str, float]]] = {}
    code_list = ",".join(f"'{c}'" for c in sorted(codes))
    if not code_list:
        return out
    sql = (
        "select stock_code, trade_date, open_price, high_price, low_price, close_price "
        f"from stock_prices where stock_code in ({code_list}) "
        f"and trade_date between '{dfrom}' and '{dto}'"
    )
    for row in psql_rows(sql):
        out[(row[0].strip(), row[1].strip())] = {
            "open": float(row[2]), "high": float(row[3]),
            "low": float(row[4]), "close": float(row[5]), "source": "db",
        }
    sql_hist = (
        "select stock_code, trade_date, close_price from stock_prices "
        f"where stock_code in ({code_list}) and trade_date <= '{dto}' "
        "order by stock_code, trade_date"
    )
    for row in psql_rows(sql_hist):
        closes_by_code.setdefault(row[0].strip(), []).append((row[1].strip(), float(row[2])))
    for (code, date), val in out.items():
        hist = closes_by_code.get(code, [])
        prev = None
        for d, c in hist:
            if d < date:
                prev = c
            else:
                break
        val["prev_close"] = prev
    return out


def naver_day_fill(codes: set[str], dates: set[str], have: dict) -> dict:
    """DB 에 없는 (종목,일)을 Naver 일봉으로 보완한다(당일 시가 확보)."""
    try:
        from naver_daily_backfill import fetch_day
    except Exception as exc:  # noqa: BLE001 — 보완 단계 실패는 커버리지로 보고
        print(f"[audit] naver 일봉 import 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
        return have
    dfrom, dto = min(dates), max(dates)
    start, end = dfrom.replace("-", ""), dto.replace("-", "")
    for code in sorted(codes):
        if all((code, d) in have for d in dates):
            continue
        try:
            rows = fetch_day(code, start, end)
        except Exception as exc:  # noqa: BLE001
            print(f"[audit] naver 일봉 {code} 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        known = [c for (cd, _d), v in sorted(have.items()) if cd == code
                 for c in [v.get("close")]]
        for _, date, o, h, l, c, _v, _tv in rows:
            key = (code, date)
            if key not in have:
                have[key] = {"open": o, "high": h, "low": l, "close": c, "source": "naver",
                             "prev_close": known[-1] if known else None}
    return have


def minute_closes(codes: set[str], dates: set[str]) -> dict[tuple[str, str], dict[int, float]]:
    """분봉 종가 — DB(minute_bars_unified) 우선, 당일은 Naver 분봉으로 보완."""
    out: dict[tuple[str, str], dict[int, float]] = {}
    code_list = ",".join(f"'{c}'" for c in sorted(codes))
    date_list = ",".join(f"'{d}'" for d in sorted(dates))
    if code_list and date_list:
        sql = (
            "select stock_code, trade_date, time, close_price from minute_bars_unified "
            f"where stock_code in ({code_list}) and trade_date in ({date_list}) "
            "and close_price is not null order by stock_code, trade_date, time"
        )
        for row in psql_rows(sql):
            t = row[2].strip().zfill(6)
            key = (row[0].strip(), row[1].strip())
            out.setdefault(key, {})[int(t[:2]) * 60 + int(t[2:4])] = float(row[3])
    missing = [(c, d) for c in codes for d in dates if (c, d) not in out]
    if not missing:
        return out
    try:
        from naver_minute_backfill import make_fetcher
        import urllib.request
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        fetch = make_fetcher(opener)
    except Exception as exc:  # noqa: BLE001
        print(f"[audit] naver 분봉 import 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
        return out
    for code, date in missing:
        try:
            _raw, parsed = fetch(code, date.replace("-", ""), date.replace("-", ""))
        except Exception as exc:  # noqa: BLE001
            print(f"[audit] naver 분봉 {code} {date} 실패: {type(exc).__name__}", file=sys.stderr)
            continue
        bars = {}
        for _d, hhmm, close, _cum in parsed:
            bars[int(hhmm[:2]) * 60 + int(hhmm[2:4])] = float(close)
        if bars:
            out[(code, date)] = bars
    return out


def pct(a, b):
    if a is None or b in (None, 0):
        return None
    return (a / b - 1.0) * 100.0


def build_rows(entries: list[dict], ohlc: dict, minutes: dict) -> list[dict]:
    """진입 1건 → 측정 행(순수 계산 — 테스트에서 직접 호출)."""
    rows = []
    for e in entries:
        key = (e["code"], e["date"])
        day = ohlc.get(key, {})
        bars = minutes.get(key) or {}
        open_px = day.get("open")
        prev_close = day.get("prev_close")
        entry_min = e["hhmm"]
        pre1 = pre2 = None
        for m in sorted(bars):
            if m < entry_min:
                pre2, pre1 = pre1, bars[m]
        exit_px = e.get("exit_price")
        hold = None
        if e.get("exit_ts"):
            try:
                t0 = datetime.fromisoformat(e["ts"])
                t1 = datetime.fromisoformat(e["exit_ts"])
                hold = round((t1 - t0).total_seconds(), 1)
            except ValueError:
                hold = None
        after = [bars[m] for m in sorted(bars) if entry_min <= m <= entry_min + 5]
        rows.append({
            "id": e["id"], "date": e["date"], "ts": e["ts"], "code": e["code"], "name": e["name"],
            "hhmm": f"{entry_min // 60:02d}:{entry_min % 60:02d}",
            "qty": e["qty"], "fill": e["price"], "reference": e.get("reference_price"),
            "trigger": e.get("trigger_price"),
            "fill_vs_ref": pct(e["price"], e.get("reference_price")),
            "open_px": open_px, "open_source": day.get("source"),
            "fill_vs_open": pct(e["price"], open_px),
            "open_vs_prevclose": pct(open_px, prev_close),
            "pre1m_dir": (None if pre1 is None or pre2 is None else (pre1 > pre2)),
            "pre1m_ret": (None if pre1 is None or pre2 in (None, 0) else (pre1 / pre2 - 1.0) * 100.0),
            "run_to_entry": pct(pre1, open_px) if pre1 is not None else None,
            "has_minute": bool(bars),
            "mfe_5m": (max(after) / e["price"] - 1.0) * 100.0 if after else None,
            "mae_5m": (min(after) / e["price"] - 1.0) * 100.0 if after else None,
            "exit_price": exit_px, "exit_reason": e.get("exit_reason"),
            "filled": not str(e.get("exit_reason") or "").startswith("entry order"),
            "ret_pct": pct(exit_px, e["price"]) if exit_px else None,
            "pnl": e.get("pnl"), "fees": e.get("fees"), "hold_sec": hold,
            "score": (e.get("candidate") or {}).get("score"),
            "edge_score": (e.get("candidate") or {}).get("edge_score"),
        })
    return rows


def rule_flags(r: dict) -> dict:
    """후보 규칙 3개의 통과 여부(값 없으면 None = 판정 불가)."""
    f1 = None if r.get("fill_vs_open") is None else r["fill_vs_open"] >= 0
    f2 = int(r["hhmm"][:2]) * 60 + int(r["hhmm"][3:]) >= 9 * 60 + 30
    f3 = r.get("pre1m_dir")
    return {"r1_fill_ge_open": f1, "r2_after_0930": f2, "r3_pre1m_up": f3}


def summarize(rows: list[dict]) -> dict:
    """집계 — 표본 수와 함께 net(저널 pnl) 평균·합계·승률."""
    pnls = [r["pnl"] for r in rows if r.get("pnl") is not None]
    refs = [r["fill_vs_ref"] for r in rows if r.get("fill_vs_ref") is not None]
    return {
        "n": len(rows),
        "net_sum": round(sum(pnls), 1) if pnls else None,
        "net_mean": round(statistics.mean(pnls), 1) if pnls else None,
        "win_rate": round(sum(1 for p in pnls if p > 0) / len(pnls), 3) if pnls else None,
        "fill_vs_ref_mean": round(statistics.mean(refs), 3) if refs else None,
    }


def welch(kept: list[float], drop: list[float]) -> dict:
    """두 평균의 Welch t 검정(정규근사 양측 p) — 표본이 작아 p 를 함께 보고한다."""
    if len(kept) < 2 or len(drop) < 2:
        return {"t": None, "p": None, "note": "표본 부족"}
    ma, mb = statistics.mean(kept), statistics.mean(drop)
    va, vb = statistics.variance(kept), statistics.variance(drop)
    se = math.sqrt(va / len(kept) + vb / len(drop))
    if se == 0:
        return {"t": None, "p": None, "note": "분산 0"}
    t = (ma - mb) / se
    return {"t": round(t, 2), "p": round(math.erfc(abs(t) / math.sqrt(2)), 3)}


def evaluate(rows: list[dict], key: str) -> dict:
    """규칙 1개 — 통과군/배제군의 net·승률·t 검정(미체결 행은 배제군에서 뺀다)."""
    traded = [r for r in rows if r.get("filled", True)]
    keep = [r for r in traded if rule_flags(r)[key] is True]
    drop = [r for r in traded if rule_flags(r)[key] is False]
    unk = [r for r in traded if rule_flags(r)[key] is None]
    kp = [r["pnl"] for r in keep if r.get("pnl") is not None]
    dp = [r["pnl"] for r in drop if r.get("pnl") is not None]
    return {"rule": key, "kept": summarize(keep), "excluded": summarize(drop),
            "undecidable": len(unk), "welch": welch(kp, dp)}


def summarize_detailed(rows: list[dict]) -> dict:
    out = {"n": len(rows)}
    fills = [r["fill_vs_ref"] for r in rows if r.get("fill_vs_ref") is not None]
    if fills:
        out["fill_vs_ref"] = {
            "n": len(fills), "mean": round(statistics.mean(fills), 3),
            "median": round(statistics.median(fills), 3),
            "min": round(min(fills), 3), "max": round(max(fills), 3),
            "n_over_05": sum(1 for x in fills if x > 0.5),
            "n_over_10": sum(1 for x in fills if x >= 1.0),
        }
    vo = [r["fill_vs_open"] for r in rows if r.get("fill_vs_open") is not None]
    if vo:
        out["fill_vs_open"] = {
            "n": len(vo), "mean": round(statistics.mean(vo), 3),
            "median": round(statistics.median(vo), 3),
            "n_below_open": sum(1 for x in vo if x < 0),
        }
    holds = [r["hold_sec"] for r in rows if r.get("hold_sec") is not None]
    if holds:
        out["hold_sec"] = {"n": len(holds), "median": round(statistics.median(holds), 1),
                           "n_under_300": sum(1 for h in holds if h <= 300)}
    out["coverage"] = {
        "minute": sum(1 for r in rows if r.get("has_minute")),
        "open": sum(1 for r in rows if r.get("open_px") is not None),
        "pre1m": sum(1 for r in rows if r.get("pre1m_dir") is not None),
    }
    return out


def dist_stats(xs: list[float], stop_width: float = 0.75) -> dict:
    """절대 변동률 분포 — 표본 수·중앙값·p90·평균·손절선 초과 비율."""
    if not xs:
        return {"n": 0}
    ordered = sorted(xs)
    return {
        "n": len(xs),
        "median": round(statistics.median(xs), 3),
        "p90": round(ordered[int(0.9 * (len(ordered) - 1))], 3),
        "mean": round(statistics.mean(xs), 3),
        "share_over_stop": round(sum(1 for x in xs if x > stop_width) / len(xs), 3),
    }


def window_stats(dfrom: str, dto: str, min_value: float) -> dict:
    """개장 직후 구간 변동성 — 09:00~09:10 vs 09:10~09:30 (ASK007 판정 근거)."""
    sql = f"""
    with px as (
      select stock_code, trade_date, time, close_price from minute_bars_unified
       where trade_date between '{dfrom}' and '{dto}' and close_price is not null
    ), tv as (
      select stock_code, trade_date, trading_value from stock_prices
       where trade_date between '{dfrom}' and '{dto}' and trading_value >= {min_value}
    ), agg as (
      select p.stock_code, p.trade_date,
             max(case when time in ('090000','0900') then close_price end) as c0900,
             max(case when time in ('090500','0905') then close_price end) as c0905,
             max(case when time in ('091000','0910') then close_price end) as c0910,
             max(case when time in ('091500','0915') then close_price end) as c0915,
             max(case when time in ('093000','0930') then close_price end) as c0930
        from px p join tv using (stock_code, trade_date)
       group by 1,2
    )
    select stock_code, trade_date, c0900, c0910, c0930 from agg
     where c0900 is not null and c0910 is not null and c0930 is not null
    """
    rows = psql_rows(sql)
    a, b, c = [], [], []
    for _code, _d, c0, c10, c30 in rows:
        c0, c10, c30 = float(c0), float(c10), float(c30)
        if c0 <= 0 or c10 <= 0:
            continue
        a.append(abs(c10 / c0 - 1.0) * 100.0)
        b.append(abs(c30 / c10 - 1.0) * 100.0)
        c.append(abs(c30 / c0 - 1.0) * 100.0)

    def stat(xs: list[float]) -> dict:
        return dist_stats(xs, stop_width=0.75)

    return {
        "from": dfrom, "to": dto, "min_trading_value": min_value,
        "open_to_0910": stat(a), "0910_to_0930": stat(b), "open_to_0930": stat(c),
    }


def write_report(payload: dict, name: str) -> tuple[str, str]:
    os.makedirs(OUT_DIR, exist_ok=True)
    json_path = os.path.join(OUT_DIR, name + ".json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    md_path = os.path.join(OUT_DIR, name + ".md")
    lines = [f"# {name}", ""]
    for section, body in payload.items():
        if section in ("rows",):
            continue
        lines.append(f"## {section}")
        lines.append("```json")
        lines.append(json.dumps(body, ensure_ascii=False, indent=1))
        lines.append("```")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return json_path, md_path


def cmd_audit(args) -> int:
    db = copy_journal()
    try:
        entries = load_entries(db, args.dfrom, args.dto, args.screener)
    finally:
        shutil.rmtree(os.path.dirname(db), ignore_errors=True)
    if not entries:
        print("[audit] 진입 0건 — 창/스크리너를 확인하라")
        return 1
    codes = {e["code"] for e in entries}
    dates = {e["date"] for e in entries}
    ohlc = daily_ohlc(codes, min(dates), max(dates))
    ohlc = naver_day_fill(codes, dates, ohlc)
    minutes = minute_closes(codes, dates)
    rows = build_rows(entries, ohlc, minutes)
    rules = {k: evaluate(rows, k) for k in ("r1_fill_ge_open", "r2_after_0930", "r3_pre1m_up")}
    both = [r for r in rows if r.get("filled", True)
            and rule_flags(r)["r1_fill_ge_open"] is True
            and rule_flags(r)["r2_after_0930"] is True]
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "window": {"from": args.dfrom, "to": args.dto, "screener": args.screener},
        "overall": summarize_detailed(rows),
        "rules": rules,
        "r1_and_r2": summarize(both),
        "rows": rows,
    }
    json_path, md_path = write_report(payload, f"entry_pattern_audit_{args.dto.replace('-', '')}")
    print(json.dumps({k: payload[k] for k in ("overall", "rules", "r1_and_r2")},
                     ensure_ascii=False, indent=1))
    print(f"[audit] rows={len(rows)} json={json_path} md={md_path}")
    return 0


def cmd_window(args) -> int:
    stats = window_stats(args.dfrom, args.dto, args.min_value)
    json_path, md_path = write_report(
        {"generated_at": datetime.now().isoformat(timespec="seconds"), "window_stats": stats},
        f"entry_window_vol_{args.dto.replace('-', '')}",
    )
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    print(f"[window] json={json_path} md={md_path}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="진입 패턴·개장 구간 변동성 감사(읽기 전용)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit")
    a.add_argument("--from", dest="dfrom", required=True)
    a.add_argument("--to", dest="dto", required=True)
    a.add_argument("--screener", default="daytrading")
    a.set_defaults(func=cmd_audit)
    w = sub.add_parser("window")
    w.add_argument("--from", dest="dfrom", required=True)
    w.add_argument("--to", dest="dto", required=True)
    w.add_argument("--min-value", dest="min_value", type=float, default=5e9)
    w.set_defaults(func=cmd_window)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
