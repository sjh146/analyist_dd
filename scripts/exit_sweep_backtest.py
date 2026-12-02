#!/usr/bin/env python3
"""청산 조합 스윕 백테스트 — 손절×목표 16조합으로 기대값 플러스 가능성을 판정한다 (DB 읽기 전용).

WHY: 유니버스 R0 진입 수익률이 평균 -0.08%(t=-4.31)로 유의하게 마이너스다(entry_rule_backtest
실측). 손절 0.75%/목표 5% 조합의 목표도달률 13.4%는 손익분기 0.75/(0.75+5.0)=13.0%를
겨우 0.4%p 넘어 기대값이 살짝 마이너스다. 가설: 목표가 너무 멀어 도달률이 낮다 → 목표를
낮추면 도달률이 올라 기대값이 플러스가 될 수 있다. 이 스크립트는 진입을 R0(09:10 이후 첫 봉
종가)로 고정하고 손절 {0.5, 0.75, 1.0, 1.5}% × 목표 {2, 3, 5, 8}% = 16조합의 청산을 같은
분봉 데이터 1회 로딩으로 전부 시뮬레이션해, 3조건 판정(평균>0 · t≥1.96 · 목표도달률>
손익분기+2%p)을 통과하는 조합이 있는지 판정한다.

실측 근거 (2026-12-02 /usr/bin/python3 psycopg2 로 실행한 조회 명령과 결과):
  SELECT count(*) FROM minute_bars_unified  -> 2,729,211행
  backtest_dates(conn, 26)                  -> 2026-09-23..2026-12-01 26거래일
  fetch_daily(conn, dates)                  -> market_data 230,421행 수신
  분봉 stock-day 11,904건 중 전일 거래대금 >= 50억 AND 당일 분봉 존재 = 6,461건 / 499종목
    (entry_rule_backtest.run 의 유니버스 필터와 동일: fetch_daily 의 prev_tv >= min_tv)
  기준 조합(손절 0.75%/목표 5%) 실측: 평균 -0.08%, t=-4.31, 목표도달률 13.4%
    vs 손익분기 13.0% — 손익분기 목표도달률 = stop/(stop+target) 정의를 여기서 채택한다.
  합성 벤치마크(2026-12-02, 391봉/15:20까지 251봉 스캔): 6,461 stock-day × 16조합
    simulate_exit 재사용 = 5.6초, 단일 패스 재구현 = 6.5초 — 재사용이 빠르고 40초 제약을
    충족하므로 entry_rule_backtest 의 simulate_exit 를 그대로 import 한다(부족한 부분은
    sweep_day 의 조합 루프뿐).

재사용: entry_rule_backtest 의 dedupe_sorted/select_entry(R0)/simulate_exit/trade_return/
compute_stats/get_conn/backtest_dates/fetch_daily/stream_minutes 를 import 한다.
멱등: DB 읽기 전용(쓰기 없음), JSON 출력은 임시 파일 + os.replace 원자 덮어쓰기(재실행 안전).
mkstemp 는 0600 권한을 만들므로 os.chmod 0644 후 교체한다 — 0600 산출물을 다른
사용자/컨테이너가 읽지 못하는 사고(기존 산출물 실측)를 막기 위함이다.
자기신고: dq_claim.record_claim 은 dq_runner_claim INSERT 가 필요해 DB 쓰기 금지와 충돌한다
(entry_rule_backtest 와 동일한 사유). 대신 소스 수신/파서 생성/실제 저장 3분리를 claim dict
로 stderr + JSON 에 내장한다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime

import psycopg2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from entry_rule_backtest import (backtest_dates, compute_stats, dedupe_sorted,
                                 fetch_daily, get_conn, select_entry,
                                 simulate_exit, stream_minutes, trade_return)

STOPS = (0.005, 0.0075, 0.01, 0.015)
TARGETS = (0.02, 0.03, 0.05, 0.08)
COST = 0.0018
TIME_EXIT_TM = "1520"
SIGNIF_T = 1.96
MIN_HIT_EDGE = 0.02


def combos():
    """손절 × 목표 16조합 (손절 오름차순, 목표 오름차순)."""
    return [(s, t) for s in STOPS for t in TARGETS]


def breakeven_hit(stop_pct, target_pct):
    """손익분기 목표도달률 = stop/(stop+target) — 승률 관점 손익분기점."""
    return stop_pct / (stop_pct + target_pct)


def sweep_day(bars, combos_):
    """한 (종목,일)의 R0 진입 고정 × 조합별 청산 -> 조합별 (수익률, 보유봉수, 사유).

    진입이 없으면 빈 목록. 조합별 청산 불가 시 None (조합 간 n 이 갈라질 수 있지만
    R0 진입(09:11 경) 이후 15:20 이전 봉이 항상 존재해 실측에서는 발생하지 않는다).
    """
    sel = select_entry(bars, "R0")
    if sel is None:
        return []
    idx, entry_px = sel
    out = []
    for stop, target in combos_:
        ex = simulate_exit(bars, idx, entry_px, stop, target)
        if ex is None:
            out.append(None)
            continue
        ex_idx, exit_px, reason = ex
        out.append((trade_return(entry_px, exit_px, COST), ex_idx - idx, reason))
    return out


def _verdict_flags(stats, breakeven):
    mean = stats.get("mean")
    t = stats.get("t")
    target_share = stats.get("target_share")
    ok_mean = mean is not None and mean > 0
    ok_t = t is not None and t >= SIGNIF_T
    ok_hit = (target_share is not None
              and target_share > breakeven + MIN_HIT_EDGE)
    return ok_mean, ok_t, ok_hit


def sweep_verdict(stats, breakeven):
    """판정 3조건: ①평균>0 ②t≥1.96 ③목표도달률>손익분기+2%p — 전부면 채택 후보."""
    ok_mean, ok_t, ok_hit = _verdict_flags(stats, breakeven)
    return "채택 후보" if ok_mean and ok_t and ok_hit else "기각"


def sort_sweep(rows):
    """평균ret% 내림차순 정렬(mean None 은 맨 뒤) — 반환은 새 목록."""
    return sorted(rows, key=lambda r: (
        r["stats"].get("mean") is not None,
        r["stats"].get("mean") if r["stats"].get("mean") is not None else float("-inf"),
    ), reverse=True)


def _collect_day(bars, key, daily, min_tv, combos_, collected, codes):
    row = daily.get(key)
    if row is None or row["prev_tv"] is None or row["prev_tv"] < min_tv:
        return 0
    for j, r in enumerate(sweep_day(bars, combos_)):
        if r is None:
            continue
        ret, hold, reason = r
        collected[j]["rets"].append(ret)
        collected[j]["holds"].append(hold)
        collected[j]["reasons"].append(reason)
    codes.add(key[0])
    return 1


def run(conn, days, min_tv):
    dates = backtest_dates(conn, days)
    if not dates:
        print("[sweep] minute_bars_unified 에 거래일이 없다", file=sys.stderr)
        return None
    daily, daily_fetched = fetch_daily(conn, dates)
    combos_ = combos()
    collected = [{"rets": [], "holds": [], "reasons": []} for _ in combos_]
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
                universe += _collect_day(bars, cur_key, daily, min_tv,
                                         combos_, collected, codes)
            cur_key = key
            bars = []
        bars.append((tm, float(close)))
    if bars:
        seen += 1
        universe += _collect_day(bars, cur_key, daily, min_tv,
                                 combos_, collected, codes)
    sweep = []
    for j, (stop, target) in enumerate(combos_):
        stats = compute_stats(collected[j]["rets"], collected[j]["holds"],
                              collected[j]["reasons"])
        be = breakeven_hit(stop, target)
        sweep.append({"stop_pct": stop, "target_pct": target,
                      "breakeven_hit": be, "stats": stats,
                      "verdict": sweep_verdict(stats, be)})
    sweep = sort_sweep(sweep)
    claim = {
        "source_rows": {"minute_bars_unified": counter[0],
                        "market_data": daily_fetched},
        "generated_rows": {"combos": len(combos_),
                           "trades_per_combo": sweep[0]["stats"]["n"]},
        "persisted_rows": {"json": 0},
    }
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "params": {"days": days, "dates": dates, "min_tv": min_tv,
                   "stops": list(STOPS), "targets": list(TARGETS),
                   "cost": COST, "time_exit": TIME_EXIT_TM},
        "universe": {"minute_stock_days": seen,
                     "eligible_stock_days": universe,
                     "eligible_stocks": len(codes)},
        "sweep": sweep,
        "claim": claim,
    }


def _p(v, nd=2):
    return "n/a" if v is None else f"{v * 100:.{nd}f}"


def _t(v):
    return "n/a" if v is None else f"{v:+.2f}"


def _ci(s):
    if s["ci_lo"] is None:
        return "n/a"
    return f"[{s['ci_lo'] * 100:+.2f},{s['ci_hi'] * 100:+.2f}]"


def _combo_label(row):
    return f"stop{row['stop_pct'] * 100:.2f}%/tgt{row['target_pct'] * 100:.1f}%"


def print_meta(payload):
    p = payload["params"]
    u = payload["universe"]
    print(f"[meta] days={p['days']} dates={p['dates'][0]}..{p['dates'][-1]} "
          f"min_tv={p['min_tv']:.0f} eligible_stock_days={u['eligible_stock_days']} "
          f"stocks={u['eligible_stocks']} cost={p['cost'] * 100:.2f}% "
          f"stops={','.join(f'{s * 100:g}' for s in p['stops'])}% "
          f"targets={','.join(f'{t * 100:g}' for t in p['targets'])}%")


def print_table(payload):
    head = (f"{'stop%':>7}{'tgt%':>7}{'n':>7}{'평균ret%':>10}{'sd%':>7}{'t':>8}"
            f"{'95%CI':>17}{'승률%':>7}{'손절%':>7}{'목표%':>7}{'시간%':>7}"
            f"{'BEP%':>7}{'판정':>11}")
    fmt = "{:>7}{:>7}{:>7}{:>10}{:>7}{:>8}{:>17}{:>7}{:>7}{:>7}{:>7}{:>7}{:>11}"
    print(head)
    for row in payload["sweep"]:
        s = row["stats"]
        print(fmt.format(f"{row['stop_pct'] * 100:.2f}",
                         f"{row['target_pct'] * 100:.1f}", f"{s['n']:,}",
                         _p(s["mean"]), _p(s["sd"]), _t(s["t"]), _ci(s),
                         _p(s["win_rate"], 1), _p(s["stop_share"], 1),
                         _p(s["target_share"], 1), _p(s["time_share"], 1),
                         _p(row["breakeven_hit"], 1), row["verdict"]))


def print_top5(payload):
    rows = payload["sweep"]
    print()
    print("★ 상위 5 조합 (평균ret% 내림차순)")
    for row in rows[:5]:
        s = row["stats"]
        be = row["breakeven_hit"]
        flags = _verdict_flags(s, be)
        print(f"  {_combo_label(row)}: n={s['n']:,} 평균={_p(s['mean'])}% "
              f"t={_t(s['t'])} 목표도달률={_p(s['target_share'])}% "
              f"(손익분기 {be * 100:.1f}%+2%p={be * 100 + 2:.1f}%) → {row['verdict']} "
              f"[평균>0 {'O' if flags[0] else 'X'} · t≥1.96 {'O' if flags[1] else 'X'} · "
              f"도달률 {'O' if flags[2] else 'X'}]")
    n_adopt = sum(1 for r in rows if r["verdict"] == "채택 후보")
    print(f"채택 후보: {n_adopt}/16")


def write_json(path, payload):
    if not path:
        return 0
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".exit_sweep_backtest_", suffix=".tmp", dir=d)
    os.chmod(tmp, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return 1


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="청산 조합 스윕 백테스트 — 손절×목표 16조합 기대값 판정(DB 읽기 전용)")
    ap.add_argument("--days", type=int, default=26, help="최근 N 거래일 (기본 26)")
    ap.add_argument("--min-tv", type=float, default=5_000_000_000,
                    help="전일 거래대금 하한 원 (기본 50억)")
    ap.add_argument("--json", dest="json_path", default=None,
                    help="결과 JSON 경로(선택)")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.days < 1:
        print("[sweep] --days 는 1 이상이어야 한다", file=sys.stderr)
        return 2
    conn = get_conn()
    try:
        payload = run(conn, args.days, args.min_tv)
    except psycopg2.Error as exc:
        print(f"[sweep] DB 오류: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    if payload is None:
        return 1
    print_meta(payload)
    print_table(payload)
    print_top5(payload)
    try:
        payload["claim"]["persisted_rows"]["json"] = write_json(args.json_path, payload)
    except OSError as exc:
        print(f"[sweep] 출력 실패: {exc}", file=sys.stderr)
        return 1
    print("[claim] " + json.dumps(payload["claim"], ensure_ascii=False,
                                  separators=(",", ":")), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
