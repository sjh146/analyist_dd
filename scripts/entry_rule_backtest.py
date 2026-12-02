#!/usr/bin/env python3
"""분봉 백테스트 — 진입 규칙 R0~R4 를 과거 분봉으로 판정한다 (DB 읽기 전용).

WHY: 라이브 판정은 +0.3%p 개선 확인에 43거래일이 필요하다(라이브 판정 계획 실측).
minute_bars_unified 26거래일 × 수백 종목을 시뮬레이션하면 같은 질문을 수 분 안에 판정한다.

규칙 (진입 = 첫 만족 봉의 close_price, "이후"는 엄밀 부등호):
  R0 기준선  : 09:10 이후 첫 봉
  R1 시가이상 : 09:10 이후 close >= 당일 시가 인 첫 봉
  R2 09:30이후 : 09:30 이후 첫 봉
  R3 1분상승  : 09:10 이후 close > 직전 봉 close 인 첫 봉
  R4 R1+R3  : 09:10 이후 close >= 시가 AND close > 직전 봉 close 인 첫 봉
청산(현행 근사, 진입 후 봉 종가 기준): 손절 -0.75% 또는 목표 +5.0% 터치 시 그 봉 종가,
둘 다 없으면 15:20 봉 종가. 비용 왕복 0.18% 차감. 보유분 = 봉 개수(분봉에 빈 분 존재).

실측 근거 (2026-12-02 /usr/bin/python3 psycopg2 로 실행한 조회와 결과):
  SELECT count(*), count(distinct stock_code), count(distinct trade_date) FROM minute_bars_unified
    -> 2,729,211행 / 899종목 / 26거래일 (min 2026-09-23, max 2026-12-01)
  SELECT source, length(time), count(*) FROM minute_bars_unified GROUP BY 1,2
    -> kis 6자리 1,037,168행 / naver 4자리 1,692,043행
  SELECT count(*) FROM minute_bars_unified WHERE open_price IS NULL
    -> 1,692,043 (naver 행 전량 open/high/low NULL — 당일 시가는 market_data 일봉에서 조달)
  정규화(4자리+'00') 후 같은 분 충돌 239,304분 중 kis vs naver 종가 차 0.05% 초과 44분
  (최대 7.64%), 일치 239,260분 -> 충돌 시 kis 우선
  stock-day(종목,일) 11,904건: 전건 09:10 이후 봉 존재, 11,902건 09:11~15:20 봉 존재,
  전건 당일 market_data open_price·trading_value 존재 (INNER JOIN 11,904)
  15:20 봉 보유 7,596건, 미보유 4,308건 중 마지막 <=15:20 봉이 15:19인 비율 3,758/4,308(87.2%)
    -> 시간청산 = <=15:20 마지막 봉(대부분 15:19)으로 근사
  1일 전체 = 391봉(09:00~15:30), 09:00 이전 봉 없음
  유니버스 예(2026-11-27): 전일 market_data 거래대금 >= 50억 259종목 / 분봉 존재 555종목

규칙 정의 정합: scripts/entry_pattern_audit.py 의 라이브 규칙(r1 fill>=시가, r2 >=09:30,
r3 직전1분상승)과 대응한다. 이 스크립트는 진입 봉을 생성하므로 경계 시각은 엄밀 부등호,
"시가이상"의 price 는 종가 근사(라이브는 reference_price 체결가)다.

멱등: DB 읽기 전용(쓰기 없음), 출력은 임시 파일 + rename 원자 덮어쓰기.
자기신고: dq_claim.record_claim 은 dq_runner_claim INSERT 가 필요해 "DB 쓰기 금지"와
충돌한다. 대신 소스 수신/파서 생성/실제 저장 3분리를 claim dict 로 stderr + JSON 에 내장한다.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
import sys
import tempfile
from datetime import datetime

import psycopg2

RULES = ("R0", "R1", "R2", "R3", "R4")
RULE_LABEL = {
    "R0": "R0 기준선",
    "R1": "R1 시가이상",
    "R2": "R2 09:30이후",
    "R3": "R3 1분상승",
    "R4": "R4 R1+R3",
}
DEFAULT_ENTRY_TM = "0910"
ENTRY_TM = {"R2": "0930"}
STOP_PCT = 0.0075
TARGET_PCT = 0.05
COST = 0.0018
TIME_EXIT_TM = "1520"
SIGNIF_T = 1.96
MIN_EDGE = 0.002


def normalize_time(raw: str) -> str:
    s = str(raw).strip()
    return s + "00" if len(s) == 4 else s


def dedupe_sorted(rows):
    """(종목,일,시각) 오름차순·kis 우선 정렬된 행에서 키당 첫 행만 남긴다."""
    prev = None
    for row in rows:
        key = row[:3]
        if key == prev:
            continue
        prev = key
        yield row


def select_entry(bars, rule, day_open=None):
    """진입 규칙 첫 만족 봉의 (인덱스, 종가) — 없으면 None.

    bars: (시각'HHMM', 종가) 오름차순 목록. "이후"는 엄밀 부등호,
    "직전 봉"은 정렬상 바로 앞 봉(분봉 빈 분 허용).
    """
    start = ENTRY_TM.get(rule, DEFAULT_ENTRY_TM)
    if rule in ("R1", "R4") and day_open is None:
        return None
    prev_close = None
    for i, (tm, close) in enumerate(bars):
        if tm <= start:
            prev_close = close
            continue
        if close is None:
            continue
        ok = False
        if rule in ("R0", "R2"):
            ok = True
        elif rule == "R1":
            ok = close >= day_open
        elif rule == "R3":
            ok = prev_close is not None and close > prev_close
        elif rule == "R4":
            ok = close >= day_open and prev_close is not None and close > prev_close
        if ok:
            return i, float(close)
        prev_close = close
    return None


def simulate_exit(bars, entry_idx, entry_price,
                  stop_pct=STOP_PCT, target_pct=TARGET_PCT,
                  time_exit_tm=TIME_EXIT_TM):
    """(청산 인덱스, 청산 종가, 사유 stop/target/time) — 청산 불가 시 None.

    진입 후 봉 종가 기준. 손절/목표를 먼저 판정하고, 둘 다 없으면
    time_exit_tm 이하 마지막 봉 종가로 시간청산. 그 이후 봉은 무시한다.
    """
    stop = entry_price * (1.0 - stop_pct)
    target = entry_price * (1.0 + target_pct)
    last = None
    for i in range(entry_idx + 1, len(bars)):
        if bars[i][0] > time_exit_tm:
            break
        last = i
    if last is None:
        return None
    for i in range(entry_idx + 1, last + 1):
        close = float(bars[i][1])
        if close <= stop:
            return i, close, "stop"
        if close >= target:
            return i, close, "target"
        if i == last:
            return i, close, "time"
    return None


def trade_return(entry_px, exit_px, cost=COST):
    return exit_px / entry_px - 1.0 - cost


def compute_stats(rets, holds, reasons):
    """(종목,일)별 수익률·보유 봉수·청산 사유 -> 규칙 통계(비율은 0~1 소수)."""
    n = len(rets)
    out = {"n": n}
    if n == 0:
        out.update(mean=None, sd=None, se=None, t=None, ci_lo=None, ci_hi=None,
                   win_rate=None, hold_mean=None, stop_share=None,
                   target_share=None, time_share=None)
        return out
    mean = statistics.fmean(rets)
    out["mean"] = mean
    out["win_rate"] = sum(1 for r in rets if r > 0) / n
    out["hold_mean"] = statistics.fmean(holds)
    for k in ("stop", "target", "time"):
        out[k + "_share"] = sum(1 for x in reasons if x == k) / n
    if n >= 2:
        sd = statistics.stdev(rets)
        se = sd / math.sqrt(n)
        out.update(sd=sd, se=se, t=(mean / se if se > 0 else None),
                   ci_lo=mean - SIGNIF_T * se, ci_hi=mean + SIGNIF_T * se)
    else:
        out.update(sd=None, se=None, t=None, ci_lo=None, ci_hi=None)
    return out


def verdict(stats, baseline_mean):
    """|t|>=1.96 이고 평균이 기준선보다 +0.2%p 이상이면 채택 후보."""
    t = stats.get("t")
    mean = stats.get("mean")
    if t is None or mean is None or baseline_mean is None:
        return "기각/유지"
    if abs(t) >= SIGNIF_T and mean >= baseline_mean + MIN_EDGE:
        return "채택 후보"
    return "기각/유지"


def run_stock_day(bars, day_open):
    """한 (종목,일)의 규칙별 1건 시뮬레이션 -> 규칙별 (수익률, 보유봉수, 사유)."""
    out = {}
    for rule in RULES:
        sel = select_entry(bars, rule, day_open)
        if sel is None:
            continue
        idx, entry_px = sel
        ex = simulate_exit(bars, idx, entry_px)
        if ex is None:
            continue
        ex_idx, exit_px, reason = ex
        out[rule] = (trade_return(entry_px, exit_px), ex_idx - idx, reason)
    return out


def get_conn():
    names = ("POSTGRES_HOST", "POSTGRES_PORT", "POSTGRES_USER",
             "POSTGRES_DB", "POSTGRES_PASSWORD")
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        print(f"[backtest] 환경변수 없음: {', '.join(missing)} — 종료", file=sys.stderr)
        raise SystemExit(2)
    return psycopg2.connect(
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ["POSTGRES_PORT"]),
        user=os.environ["POSTGRES_USER"],
        dbname=os.environ["POSTGRES_DB"],
        password=os.environ["POSTGRES_PASSWORD"],
    )


def backtest_dates(conn, days):
    cur = conn.cursor()
    cur.execute(
        "select trade_date from minute_bars_unified group by trade_date "
        "order by trade_date desc limit %s", (days,))
    rows = sorted(r[0].isoformat() for r in cur.fetchall())
    cur.close()
    return rows


def fetch_daily(conn, dates):
    """(종목,일) -> {open: 당일 시가, prev_tv: 직전 거래일 거래대금}.

    당일 시가가 없거나 직전 거래일 행(거래대금)이 없으면 항목 자체를 만들지 않아
    해당 (종목,일)은 유니버스에서 제외된다.
    """
    dates_set = set(dates)
    dmin, dmax = min(dates), max(dates)
    cur = conn.cursor()
    cur.execute(
        "select stock_code, trade_date::text, open_price, trading_value "
        "from market_data where trade_date between "
        "(%s::date - interval '20 days') and %s::date "
        "order by stock_code, trade_date", (dmin, dmax))
    by_code = {}
    fetched = 0
    for code, d, opn, tv in cur.fetchall():
        fetched += 1
        by_code.setdefault(code, []).append((d, opn, tv))
    cur.close()
    out = {}
    for code, hist in by_code.items():
        prev = None
        for d, opn, tv in hist:
            if d in dates_set and opn is not None:
                prev_tv = prev[1] if prev is not None and prev[1] is not None else None
                out[(code, d)] = {"open": float(opn), "prev_tv": prev_tv}
            prev = (d, tv)
    return out, fetched


def stream_minutes(conn, dates):
    """분봉 원행 (종목,일,'HHMM',종가) — 정규화 시각·kis 우선 정렬 스트림."""
    counter = [0]

    def gen():
        cur = conn.cursor()
        cur.execute(
            "select stock_code, trade_date::text, time, close_price "
            "from minute_bars_unified where trade_date = any(%s::date[]) "
            "order by stock_code, trade_date, "
            "case when length(time) = 4 then time || '00' else time end, "
            "case when source = 'kis' then 0 else 1 end", ([dates],))
        while True:
            batch = cur.fetchmany(10000)
            if not batch:
                break
            for code, d, tm, close in batch:
                counter[0] += 1
                yield code, d, normalize_time(tm)[:4], close
        cur.close()

    return gen(), counter


def _sim_day(bars, key, daily, min_tv, collected, codes):
    row = daily.get(key)
    if row is None or row["prev_tv"] is None or row["prev_tv"] < min_tv:
        return 0
    for rule, (ret, hold, reason) in run_stock_day(bars, row["open"]).items():
        collected[rule]["rets"].append(ret)
        collected[rule]["holds"].append(hold)
        collected[rule]["reasons"].append(reason)
    codes.add(key[0])
    return 1


def run(conn, days, min_tv):
    dates = backtest_dates(conn, days)
    if not dates:
        print("[backtest] minute_bars_unified 에 거래일이 없다", file=sys.stderr)
        return None
    daily, daily_fetched = fetch_daily(conn, dates)
    collected = {r: {"rets": [], "holds": [], "reasons": []} for r in RULES}
    universe = 0
    seen = 0
    codes = set()
    cur_key = None
    bars = []
    rows, counter = stream_minutes(conn, dates)
    for code, d, tm, close in dedupe_sorted(rows):
        if close is None:
            continue
        key = (code, d)
        if key != cur_key:
            if bars:
                seen += 1
                universe += _sim_day(bars, cur_key, daily, min_tv, collected, codes)
            cur_key = key
            bars = []
        bars.append((tm, float(close)))
    if bars:
        seen += 1
        universe += _sim_day(bars, cur_key, daily, min_tv, collected, codes)
    stats = {r: compute_stats(collected[r]["rets"], collected[r]["holds"],
                              collected[r]["reasons"]) for r in RULES}
    base_mean = stats["R0"].get("mean")
    verdicts = {r: ("기준선" if r == "R0" else verdict(stats[r], base_mean))
                for r in RULES}
    claim = {
        "source_rows": {"minute_bars_unified": counter[0],
                        "market_data": daily_fetched},
        "generated_rows": {r: stats[r]["n"] for r in RULES},
        "persisted_rows": {"json": 0, "csv": 0},
    }
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "params": {"days": days, "dates": dates, "min_tv": min_tv,
                   "stop_pct": STOP_PCT, "target_pct": TARGET_PCT,
                   "cost": COST, "time_exit": TIME_EXIT_TM},
        "universe": {"minute_stock_days": seen,
                     "eligible_stock_days": universe,
                     "eligible_stocks": len(codes)},
        "rules": stats,
        "verdicts": verdicts,
        "claim": claim,
    }


def print_meta(payload):
    p = payload["params"]
    u = payload["universe"]
    print(f"[meta] days={p['days']} dates={p['dates'][0]}..{p['dates'][-1]} "
          f"min_tv={p['min_tv']:.0f} eligible_stock_days={u['eligible_stock_days']} "
          f"stocks={u['eligible_stocks']} cost={p['cost'] * 100:.2f}% "
          f"stop={p['stop_pct'] * 100:.2f}% target={p['target_pct'] * 100:.1f}%")


def print_table(stats):
    head = (f"{'규칙':<10}{'n':>8}{'평균ret%':>10}{'sd':>8}{'t':>8}{'95%CI':>15}"
            f"{'승률':>8}{'보유분':>9}{'손절%':>8}{'목표%':>8}{'시간%':>8}")
    print(head)
    for rule in RULES:
        s = stats[rule]
        n_c = f"{s['n']:,}"
        mean_c = "n/a" if s["mean"] is None else f"{s['mean'] * 100:+.2f}"
        sd_c = "n/a" if s["sd"] is None else f"{s['sd'] * 100:.2f}"
        t_c = "n/a" if s["t"] is None else f"{s['t']:+.2f}"
        ci_c = "n/a" if s["t"] is None else (
            f"[{s['ci_lo'] * 100:+.2f},{s['ci_hi'] * 100:+.2f}]")
        win_c = "n/a" if s["win_rate"] is None else f"{s['win_rate'] * 100:.1f}"
        hold_c = "n/a" if s["hold_mean"] is None else f"{s['hold_mean']:.1f}"
        stop_c = "n/a" if s["stop_share"] is None else f"{s['stop_share'] * 100:.1f}"
        tgt_c = "n/a" if s["target_share"] is None else f"{s['target_share'] * 100:.1f}"
        tim_c = "n/a" if s["time_share"] is None else f"{s['time_share'] * 100:.1f}"
        print(f"{RULE_LABEL[rule]:<10}{n_c:>8}{mean_c:>10}{sd_c:>8}{t_c:>8}{ci_c:>15}"
              f"{win_c:>8}{hold_c:>9}{stop_c:>8}{tgt_c:>8}{tim_c:>8}")


def print_verdicts(stats, verdicts):
    base_mean = stats["R0"].get("mean")
    print()
    for rule in RULES:
        if rule == "R0":
            print("판정: R0 기준선 → 기준선")
            continue
        s = stats[rule]
        t_c = "n/a" if s["t"] is None else f"{s['t']:+.2f}"
        delta = "n/a" if s["mean"] is None or base_mean is None else (
            f"{(s['mean'] - base_mean) * 100:+.2f}")
        print(f"판정: {RULE_LABEL[rule]} → {verdicts[rule]} (t={t_c}, 평균 {delta}%p vs 기준선)")


def _pct(v, nd=4):
    return None if v is None else round(v * 100.0, nd)


def write_csv(path, stats, verdicts):
    if not path:
        return 0
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".entry_rule_backtest_", suffix=".tmp", dir=d)
    with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["rule", "n", "mean_ret_pct", "sd", "t", "ci_lo_pct", "ci_hi_pct",
                    "win_rate", "hold_min", "stop_pct", "target_pct", "time_pct",
                    "verdict"])
        for rule in RULES:
            s = stats[rule]
            w.writerow([rule, s["n"], _pct(s["mean"]), s["sd"], s["t"],
                        _pct(s["ci_lo"]), _pct(s["ci_hi"]), _pct(s["win_rate"]),
                        s["hold_mean"], _pct(s["stop_share"]),
                        _pct(s["target_share"]), _pct(s["time_share"]),
                        verdicts[rule]])
    os.replace(tmp, path)
    return len(RULES)


def write_json(path, payload):
    if not path:
        return 0
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".entry_rule_backtest_", suffix=".tmp", dir=d)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return 1


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="분봉 백테스트 — 진입 규칙 R0~R4 과거 판정(DB 읽기 전용)")
    ap.add_argument("--days", type=int, default=26, help="최근 N 거래일 (기본 26)")
    ap.add_argument("--min-tv", type=float, default=5_000_000_000,
                    help="전일 거래대금 하한 원 (기본 50억)")
    ap.add_argument("--json", dest="json_path", default=None,
                    help="결과 JSON 경로(선택)")
    ap.add_argument("--csv", dest="csv_path", default=None,
                    help="결과 CSV 경로(선택)")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.days < 1:
        print("[backtest] --days 는 1 이상이어야 한다", file=sys.stderr)
        return 2
    conn = get_conn()
    try:
        payload = run(conn, args.days, args.min_tv)
    except psycopg2.Error as exc:
        print(f"[backtest] DB 오류: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    if payload is None:
        return 1
    print_meta(payload)
    print_table(payload["rules"])
    print_verdicts(payload["rules"], payload["verdicts"])
    try:
        n_csv = write_csv(args.csv_path, payload["rules"], payload["verdicts"])
        payload["claim"]["persisted_rows"] = {
            "json": 1 if args.json_path else 0, "csv": n_csv}
        write_json(args.json_path, payload)
    except OSError as exc:
        print(f"[backtest] 출력 실패: {exc}", file=sys.stderr)
        return 1
    print("[claim] " + json.dumps(payload["claim"], ensure_ascii=False,
                                  separators=(",", ":")), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
