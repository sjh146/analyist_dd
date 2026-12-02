#!/usr/bin/env python3
"""선별 피처 백테스트 — "어떤 종목을 사나"를 과거 26일로 판정한다 (DB 읽기 전용).

WHY: entry_rule_backtest.py 가 "언제 사나"(진입 규칙 R1~R4)를 판정해 전부 기각했다
(작업 지시 실측: 26일 R1 -0.13%, R2 -0.03%). 같은 프레임(분봉 시뮬)으로 축을 바꿔
"어떤 특성의 종목을 사나"를 본다. 진입은 R0(09:10 이후 첫 봉 종가)로 고정하고,
각 stock-day 를 5개 선별 피처의 5분위로 나눠 분위별 수익률 격차(Q5-Q1)가 엣지인지
판정한다. 청산·비용은 기존과 동일(손절 0.75% · 목표 5% · 15:20 시간청산 · 왕복 0.18%).

피처 정의 (전일 D-1 까지의 일봉만 — 미래정보 금지. gap_pct 만 당일 시가를 쓰는데,
시가는 09:00 확정이라 R0 진입 09:10 이전에 이미 알려진 값이다):
  atr14_pct = 마지막 14개 TR 단순평균 / D-1 종가 * 100 (와일더 스무딩 아님 — 스무딩은
              시드가 14일보다 훨씬 전 이력에 의존해 "전일까지" 경계가 모호해지고,
              단순평균은 15개 행만으로 결정적이라 검증 가능)
  ret20_pct = (C[D-1] / C[D-21] - 1) * 100
  vol_ratio = V[D-1] / mean(V[D-21..D-2])
  gap_pct   = (O[D] / C[D-1] - 1) * 100
  tv_eok    = trading_value[D-1] / 1e8 (억원)
피처 이력이 부족한 stock-day(21거래일 미만 이력 등)는 **전 피처에서** 제외한다 —
피처 간 분위 유니버스를 동일하게 유지해야 Q5-Q1 비교가 공정하기 때문이다.
분위 분할은 동점을 같은 분위로 묶고(경계를 찢지 않음) 하위 분위에 배정한다.

판정 3조건(모두 충족 시 "채택 후보", 아니면 "기각"):
  ① 단조성: Q1..Q5 평균이 엄밀 단조 증가 또는 감소
  ② 스프레드: Q5-Q1 >= +0.2%p (spec 문구 그대로 — 감소 단조는 부호가 음이라 통과 불가)
  ③ 극단 분위 t: 증가면 Q5, 감소면 Q1 의 t >= 1.96 (t>=1.96 이면 평균은 자동 양수)

실측 근거 (2026-12-02 /usr/bin/python3 psycopg2 로 실행한 조회):
  SELECT column_name FROM information_schema.columns WHERE table_name='market_data'
    -> open_price/high_price/low_price/close_price/volume/trading_value 전부 존재
  SELECT min(trade_date), max(trade_date), count(distinct trade_date) FROM market_data
    -> 2023-01-02..2026-12-01, 955거래일 -> ATR14·ret20·vol_ratio(최대 21거래일 이력)는
       26일 창 전 구간에서 확보 가능
  minute_bars_unified: 2,729,211행/899종목/26일 (entry_rule_backtest.py 문서화 실측 재사용)
  유니버스는 entry_rule_backtest 와 동일: 전일 market_data.trading_value >= 50억
  AND 당일 분봉 존재. 작업 지시 사전 실측: 26일 유니버스 6,461 stock-day.

재사용: entry_rule_backtest 의 select_entry(R0)/simulate_exit/trade_return/
compute_stats/stream_minutes/dedupe_sorted/get_conn/backtest_dates 를 import 한다(복사 없음).
fetch_daily 는 open·prev_tv 만 돌려줘 피처에 필요한 고·저·종가·거래량 이력이 없어
이 파일에 fetch_daily_history 를 둔다(전일까지 이력이 필요한 이유는 위 피처 정의).

멱등: DB 읽기 전용(쓰기 없음), 출력은 임시 파일 + rename 원자 덮어쓰기(재실행 안전).
출력은 mkstemp 기본 0600 을 0644 로 올린다 — 0600 이면 작성자 외 프로세스(오케스트레이터 등)가
읽지 못해 "파일은 있는데 읽기 실패" 사고가 났던 실측이 있다(컨테이너 산출물 chmod 메모).
자기신고: dq_claim.record_claim 은 dq_runner_claim INSERT 가 필요해 "DB 읽기 금지"와
충돌한다(entry_rule_backtest.py 문서화와 동일 판단). 소스 수신/파서 생성/실제 저장
3분리를 claim dict 로 stderr + JSON 에 내장한다.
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

import entry_rule_backtest as eb

FEATURES = ("atr14_pct", "ret20_pct", "vol_ratio", "gap_pct", "tv_eok")
QUINTILE_LABELS = ("Q1", "Q2", "Q3", "Q4", "Q5")
LOOKBACK_RET = 20
LOOKBACK_ATR = 14
MIN_SPREAD_PCT = 0.2
DAILY_LOOKBACK_DAYS = 35


def atr14_pct(window):
    """15개 (high, low, close) 창 -> 마지막 14개 TR 단순평균 / 마지막 종가 * 100.

    TR_i = max(H-L, |H-C[i-1]|, |L-C[i-1]|), i=1..14 (첫 행은 직전 종가로만 쓰임).
    창이 15개 미만이거나 결측·종가 0 이면 None.
    """
    if len(window) < LOOKBACK_ATR + 1:
        return None
    if any(x is None for row in window for x in row):
        return None
    if window[-1][2] <= 0:
        return None
    trs = []
    for i in range(1, len(window)):
        h, l, c = window[i]
        pc = window[i - 1][2]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return statistics.fmean(trs) / window[-1][2] * 100.0


def ret20_pct(closes):
    """D-21..D-1 종가 21개 -> (마지막 / 첫 - 1) * 100. 이력 부족·결측·0가 시 None."""
    if len(closes) < LOOKBACK_RET + 1 or any(c is None for c in closes):
        return None
    if closes[0] <= 0:
        return None
    return (closes[-1] / closes[0] - 1.0) * 100.0


def vol_ratio(volumes):
    """D-21..D-1 거래량 21개 -> 마지막(전일) / 직전 20일 평균. 결측·평균 0 시 None."""
    if len(volumes) < LOOKBACK_RET + 1 or any(v is None for v in volumes):
        return None
    base = statistics.fmean(volumes[:-1])
    if base <= 0:
        return None
    return volumes[-1] / base


def gap_pct(open_today, prev_close):
    """(당일 시가 / 전일 종가 - 1) * 100. 결측·전일 종가 0 시 None."""
    if open_today is None or prev_close is None or prev_close <= 0:
        return None
    return (open_today / prev_close - 1.0) * 100.0


def tv_eok(trading_value):
    """전일 거래대금 원 -> 억원. 결측 시 None."""
    if trading_value is None:
        return None
    return trading_value / 1e8


def compute_features(hist, idx):
    """(종목, D) 의 피처 dict — D 이전 일봉만 사용(당일 시가는 gap 에만). 부족/결측 시 None.

    hist: (o, h, l, c, v, tv) 오름차순, idx: D 의 위치. ret20·vol_ratio 는 21거래일,
    ATR14 는 15거래일 이력이 필요하므로 idx < 21 이면 None.
    """
    if idx < LOOKBACK_RET + 1 or idx >= len(hist):
        return None
    cur = hist[idx]
    prev = hist[idx - 1]
    closes = [r[3] for r in hist[idx - LOOKBACK_RET - 1:idx]]
    volumes = [r[4] for r in hist[idx - LOOKBACK_RET - 1:idx]]
    window = [(r[1], r[2], r[3]) for r in hist[idx - LOOKBACK_ATR - 1:idx]]
    out = {
        "atr14_pct": atr14_pct(window),
        "ret20_pct": ret20_pct(closes),
        "vol_ratio": vol_ratio(volumes),
        "gap_pct": gap_pct(cur[0], prev[3]),
        "tv_eok": tv_eok(prev[5]),
    }
    if any(v is None for v in out.values()):
        return None
    return out


def quintile_labels(values, n_q=5):
    """값 리스트 -> 분위 라벨(0..n_q-1) 리스트. 동점은 같은 분위로(경계를 찢지 않음, 하위 배정)."""
    n = len(values)
    if n == 0:
        return []
    order = sorted(range(n), key=values.__getitem__)
    labels = [0] * n
    pos = 0
    while pos < n:
        end = pos + 1
        v = values[order[pos]]
        while end < n and values[order[end]] == v:
            end += 1
        q = min(n_q - 1, pos * n_q // n)
        for k in range(pos, end):
            labels[order[k]] = q
        pos = end
    return labels


def monotone_direction(means):
    """평균 리스트가 엄밀 단조면 +1(증가)/-1(감소), 아니면 0. None 포함·원소 2개 미만 시 0."""
    if len(means) < 2 or any(m is None for m in means):
        return 0
    if all(means[i] < means[i + 1] for i in range(len(means) - 1)):
        return 1
    if all(means[i] > means[i + 1] for i in range(len(means) - 1)):
        return -1
    return 0


def spread_pct(mean_q1, mean_q5):
    """(Q5평균 - Q1평균) * 100 (%p) — 결측이면 None."""
    if mean_q1 is None or mean_q5 is None:
        return None
    return (mean_q5 - mean_q1) * 100.0


def judge_feature(stats_by_q, direction):
    """분위 통계(Q1..Q5, mean/t 키) -> 판정. 3조건: 단조성·스프레드>=+0.2%p·극단 분위 t>=1.96.

    극단 분위는 증가(Q5)·감소(Q1) 쪽. 감소 단조는 Q5-Q1 이 음수라 스프레드 조건에서
    걸린다(spec 문구 "Q5-Q1 >= +0.2%p" 를 그대로 구현).
    """
    means = [s.get("mean") for s in stats_by_q]
    sp = spread_pct(means[0], means[-1])
    cond_mono = direction in (1, -1)
    cond_spread = sp is not None and sp >= MIN_SPREAD_PCT
    ext = {1: 4, -1: 0}.get(direction)
    t_ext = None
    if ext is not None:
        t_ext = stats_by_q[ext].get("t")
    cond_t = t_ext is not None and t_ext >= eb.SIGNIF_T
    failed = []
    if not cond_mono:
        failed.append("단조성")
    if not cond_spread:
        failed.append("스프레드")
    if not cond_t:
        failed.append("t")
    return {
        "adopted": cond_mono and cond_spread and cond_t,
        "spread_pct": sp,
        "monotone": cond_mono,
        "direction": direction,
        "t_ext": t_ext,
        "failed": failed,
    }


def pearson(xs, ys):
    """Pearson 상관 — 길이 불일치·원소 2개 미만·분산 0 이면 None."""
    if len(xs) < 2 or len(xs) != len(ys):
        return None
    mx = statistics.fmean(xs)
    my = statistics.fmean(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 0 or vy <= 0:
        return None
    return cov / math.sqrt(vx * vy)


def fetch_daily_history(conn, dates):
    """종목 -> {"rows": [(o,h,l,c,v,tv)], "idx": {일자: 위치}} (오름차순).

    피처 최대 이력 21거래일(약 30일)보다 넉넉히 35일 전부터 가져온다.
    entry_rule_backtest.fetch_daily 는 (일자, 시가, 전일 거래대금) 만 돌려줘
    ATR14/ret20/vol_ratio 에 필요한 고가·저가·종가·거래량 이력을 만들 수 없다.
    """
    dmin, dmax = min(dates), max(dates)
    cur = conn.cursor()
    cur.execute(
        "select stock_code, trade_date::text, open_price, high_price, low_price, "
        "close_price, volume, trading_value from market_data "
        "where trade_date between %s::date - %s and %s::date "
        "order by stock_code, trade_date", (dmin, DAILY_LOOKBACK_DAYS, dmax))
    by_code = {}
    fetched = 0
    for code, d, o, h, l, c, v, tv in cur.fetchall():
        fetched += 1
        rec = by_code.setdefault(code, {"rows": [], "idx": {}})
        rec["idx"][d] = len(rec["rows"])
        rec["rows"].append((
            float(o) if o is not None else None,
            float(h) if h is not None else None,
            float(l) if l is not None else None,
            float(c) if c is not None else None,
            float(v) if v is not None else None,
            float(tv) if tv is not None else None))
    cur.close()
    return by_code, fetched


def _sim_selection_day(bars, code, d, daily, min_tv, collected, counters):
    """한 (종목,일)의 R0 시뮬 + 피처 계산 -> 수집. 미자격 사유는 counters 로 집계."""
    rec = daily.get(code)
    if rec is None:
        return
    idx = rec["idx"].get(d)
    if idx is None or idx < 1:
        return
    prev_tv = rec["rows"][idx - 1][5]
    if prev_tv is None or prev_tv < min_tv:
        return
    counters["eligible"] += 1
    feats = compute_features(rec["rows"], idx)
    if feats is None:
        counters["no_features"] += 1
        return
    sel = eb.select_entry(bars, "R0")
    if sel is None:
        counters["no_entry"] += 1
        return
    entry_idx, entry_px = sel
    ex = eb.simulate_exit(bars, entry_idx, entry_px)
    if ex is None:
        counters["no_exit"] += 1
        return
    ex_idx, exit_px, reason = ex
    collected["features"].append(feats)
    collected["rets"].append(eb.trade_return(entry_px, exit_px))
    collected["holds"].append(ex_idx - entry_idx)
    collected["reasons"].append(reason)
    collected["codes"].add(code)
    counters["traded"] += 1


def run(conn, days, min_tv):
    dates = eb.backtest_dates(conn, days)
    if not dates:
        print("[selection] minute_bars_unified 에 거래일이 없다", file=sys.stderr)
        return None
    daily, daily_fetched = fetch_daily_history(conn, dates)
    collected = {"features": [], "rets": [], "holds": [], "reasons": [], "codes": set()}
    counters = {"seen": 0, "eligible": 0, "no_features": 0, "no_entry": 0,
                "no_exit": 0, "traded": 0}
    cur_key = None
    bars = []
    rows, counter = eb.stream_minutes(conn, dates)
    for code, d, tm, close in eb.dedupe_sorted(rows):
        if close is None:
            continue
        key = (code, d)
        if key != cur_key:
            if bars:
                counters["seen"] += 1
                _sim_selection_day(bars, cur_key[0], cur_key[1], daily, min_tv,
                                   collected, counters)
            cur_key = key
            bars = []
        bars.append((tm, float(close)))
    if bars:
        counters["seen"] += 1
        _sim_selection_day(bars, cur_key[0], cur_key[1], daily, min_tv,
                           collected, counters)
    features_out = {}
    for name in FEATURES:
        values = [f[name] for f in collected["features"]]
        labels = quintile_labels(values)
        buckets = [[] for _ in range(5)]
        for i, q in enumerate(labels):
            buckets[q].append(i)
        stats_by_q = [
            eb.compute_stats(
                [collected["rets"][i] for i in buckets[q]],
                [collected["holds"][i] for i in buckets[q]],
                [collected["reasons"][i] for i in buckets[q]])
            for q in range(5)]
        direction = monotone_direction([s["mean"] for s in stats_by_q])
        features_out[name] = {
            "quintiles": stats_by_q,
            "verdict": judge_feature(stats_by_q, direction),
        }
    correlations = {}
    for ai, a in enumerate(FEATURES):
        for b in FEATURES[ai + 1:]:
            xs = [f[a] for f in collected["features"]]
            ys = [f[b] for f in collected["features"]]
            correlations[f"{a}|{b}"] = pearson(xs, ys)
    claim = {
        "source_rows": {"minute_bars_unified": counter[0],
                        "market_data": daily_fetched},
        "generated_rows": {"feature_quintile_rows": len(FEATURES) * 5,
                           "correlation_rows": len(correlations)},
        "persisted_rows": {"json": 0, "csv": 0},
    }
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "params": {"days": days, "dates": dates, "min_tv": min_tv,
                   "stop_pct": eb.STOP_PCT, "target_pct": eb.TARGET_PCT,
                   "cost": eb.COST, "time_exit": eb.TIME_EXIT_TM},
        "universe": {"minute_stock_days": counters["seen"],
                     "eligible_stock_days": counters["eligible"],
                     "traded_stock_days": counters["traded"],
                     "no_features": counters["no_features"],
                     "no_entry": counters["no_entry"],
                     "no_exit": counters["no_exit"],
                     "stocks": len(collected["codes"])},
        "features": features_out,
        "correlations": correlations,
        "claim": claim,
    }


def print_meta(payload):
    p = payload["params"]
    u = payload["universe"]
    print(f"[meta] days={p['days']} dates={p['dates'][0]}..{p['dates'][-1]} "
          f"min_tv={p['min_tv']:.0f} minute_stock_days={u['minute_stock_days']} "
          f"eligible={u['eligible_stock_days']} traded={u['traded_stock_days']} "
          f"stocks={u['stocks']} cost={p['cost'] * 100:.2f}% "
          f"stop={p['stop_pct'] * 100:.2f}% target={p['target_pct'] * 100:.1f}%")


def _pct_cell(v, nd=2):
    return "n/a" if v is None else f"{v * 100:+.{nd}f}"


def print_table(payload):
    print(f"{'피처':<12}{'분위':<6}{'n':>8}{'평균ret%':>10}{'sd':>8}{'t':>8}"
          f"{'95%CI':>15}{'승률':>8}")
    for name in FEATURES:
        qs = payload["features"][name]["quintiles"]
        for qi, s in enumerate(qs):
            t_c = "n/a" if s["t"] is None else f"{s['t']:+.2f}"
            ci_c = "n/a" if s["t"] is None else (
                f"[{s['ci_lo'] * 100:+.2f},{s['ci_hi'] * 100:+.2f}]")
            win_c = "n/a" if s["win_rate"] is None else f"{s['win_rate'] * 100:.1f}"
            print(f"{name:<12}{QUINTILE_LABELS[qi]:<6}{s['n']:>8,}"
                  f"{_pct_cell(s['mean']):>10}{_pct_cell(s['sd']):>8}{t_c:>8}"
                  f"{ci_c:>15}{win_c:>8}")


def print_feature_verdicts(payload):
    print()
    for name in FEATURES:
        v = payload["features"][name]["verdict"]
        sp = "n/a" if v["spread_pct"] is None else f"{v['spread_pct']:+.2f}"
        mono = "O" if v["monotone"] else "X"
        if v["adopted"]:
            print(f"판정: {name:<12} → Q5-Q1 {sp}%p · 단조성 {mono} · 판정: 채택 후보")
        else:
            print(f"판정: {name:<12} → Q5-Q1 {sp}%p · 단조성 {mono} · 판정: 기각 "
                  f"({', '.join(v['failed'])})")


def print_correlations(payload):
    print()
    print("상관(Pearson):")
    for pair, r in payload["correlations"].items():
        a, b = pair.split("|")
        rc = "n/a" if r is None else f"{r:+.3f}"
        print(f"  {a:<12} vs {b:<12} : {rc}")


def print_summary(payload):
    print()
    print("요약:")
    for name in FEATURES:
        v = payload["features"][name]["verdict"]
        print(f"  {name:<12} → {'채택 후보' if v['adopted'] else '기각'}")


def _pct(v, nd=4):
    return None if v is None else round(v * 100.0, nd)


def write_csv(path, payload):
    if not path:
        return 0
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".selection_edge_backtest_", suffix=".tmp", dir=d)
    os.chmod(tmp, 0o644)
    with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["feature", "quintile", "n", "mean_ret_pct", "sd", "t",
                    "ci_lo_pct", "ci_hi_pct", "win_rate", "hold_mean",
                    "stop_pct", "target_pct", "time_pct", "spread_q5q1_pct",
                    "monotone", "t_ext", "verdict"])
        for name in FEATURES:
            fe = payload["features"][name]
            v = fe["verdict"]
            for qi, s in enumerate(fe["quintiles"]):
                w.writerow([name, QUINTILE_LABELS[qi], s["n"], _pct(s["mean"]),
                            s["sd"], s["t"], _pct(s["ci_lo"]), _pct(s["ci_hi"]),
                            _pct(s["win_rate"]), s["hold_mean"], _pct(s["stop_share"]),
                            _pct(s["target_share"]), _pct(s["time_share"]),
                            v["spread_pct"], v["monotone"], v["t_ext"],
                            "채택 후보" if v["adopted"] else "기각"])
    os.replace(tmp, path)
    return len(FEATURES) * 5


def write_json(path, payload):
    if not path:
        return 0
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".selection_edge_backtest_", suffix=".tmp", dir=d)
    os.chmod(tmp, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return 1


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="선별 피처 백테스트 — 5분위 엣지 판정(DB 읽기 전용)")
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
        print("[selection] --days 는 1 이상이어야 한다", file=sys.stderr)
        return 2
    conn = eb.get_conn()
    try:
        payload = run(conn, args.days, args.min_tv)
    except psycopg2.Error as exc:
        print(f"[selection] DB 오류: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    if payload is None:
        return 1
    print_meta(payload)
    print_table(payload)
    print_feature_verdicts(payload)
    print_correlations(payload)
    print_summary(payload)
    try:
        n_csv = write_csv(args.csv_path, payload)
        payload["claim"]["persisted_rows"] = {
            "json": 1 if args.json_path else 0, "csv": n_csv}
        write_json(args.json_path, payload)
    except OSError as exc:
        print(f"[selection] 출력 실패: {exc}", file=sys.stderr)
        return 1
    print("[claim] " + json.dumps(payload["claim"], ensure_ascii=False,
                                  separators=(",", ":")), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
