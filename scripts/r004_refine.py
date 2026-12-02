#!/usr/bin/env python3
"""R004(오버나이트 모멘텀) 실행 파라미터 정련 — "하루 몇 종목, 어떤 기준, 어떤 국면"을 910일로 판정.

WHY: R004 는 단타 계열 전부 기각 후 유일하게 살아남은 신호다(docs/OVERNIGHT_MOMENTUM_R004.md:
전체 +0.113%/거래·t=8.63·3/4년 양수). 그런데 "하루에 몇 종목, 어떤 기준으로 고르고, 어떤
국면에서만 할 것인가"는 미정이었다 — 포워드 원장(overnight_forward_test)은 등락률 최소 1종목
규칙을 실측으로 정했지만(n=953, +0.2059%/t=2.53), K>1 이나 국면 필터는 측정된 적이 없다.
이 스크립트는 같은 910일 표본에서 4축을 한 번에 분해한다:
  (A) 등락률 구간 3.45~5/5~8/8~12/12~25%   (B) 유동성 50~100억/100~300억/300억+
  (C) 시장 국면 = D일 상승 종목 비율(breadth) 3분위 — 국면 필터 후보
  (D) 포트폴리오 시뮬 — 선택기준 2(minDayChg 등락률 작은 순/maxDayChg 큰 순) × K 3(1/3/5),
      매일 100% 회전·동일가중, 후보가 K보다 적으면 있는 만큼, 0이면 현금(수익 0).

판정 규칙(스펙): (A)(B)(C) 구간별 t>=1.96 이고 평균 >= 전체 평균 +0.05%p 면 "우위 구간".
(D) 는 Sharpe 최고 조합을 채택 후보로 제시하되 MaxDD >= -10% 여야 한다(아니면 후보 없음).

전제(스펙): D일 종가 매수 → D+1 시가 매도(S1), 비용 왕복 0.18%, 유니버스는
overnight_backtest 와 동일(종가>=1,000 · 거래대금>=50억 · D 등락률 +3.45~+25% · 상하한 제외).
+3.45% 하한 근거는 OVERNIGHT_MOMENTUM_R004.md — 그 아래는 단타 신호 영역과 겹친다.
breadth 분모 = 당일 유니버스 행(종가>=1,000·거래대금>=50억·전일종가 존재·상하한 제외),
분자 = 당일등락률>0 행. 3분위는 거래일 수 기준 동수 분할. (D) 시계열에는 현금일을 수익 0
으로 포함한다(자본곡선 그대로). 일승률 분모는 거래일(포지션 보유일)만 센다. 연율은 기하
(1+누적)^(250/n)-1, Sharpe 는 일간 mean/sd*√250.

실측 근거 (2026-12-02 /usr/bin/python3 psycopg2 로 실행한 조회):
  select count(*), count(distinct stock_code), count(distinct trade_date),
         min(trade_date), max(trade_date) from market_data where trade_date <= '2026-09-23'
    -> 3,093,362행 / 3,971종목 / 910거래일 (2023-01-02..2026-09-23)
       (스펙 스냅샷 3,093,147/3,970/910 과 215행·1종목 차이 — 라이브 DB 성장분)
  with w as (select stock_code, trade_date, close_price, trading_value,
         lag(close_price) over (partition by stock_code order by trade_date) as prev_close,
         lead(open_price, 1) over (partition by stock_code order by trade_date) as next_open
         from market_data where trade_date <= '2026-09-23')
  select count(*), avg(next_open/close_price - 1.0 - 0.0018)*100,
         avg(next_open/close_price - 1.0 - 0.0018)
           / (stddev_samp(next_open/close_price - 1.0 - 0.0018) / sqrt(count(*)))
  from w where trade_date between '2023-01-01' and '2026-09-23'
    and close_price >= 1000 and trading_value >= 5000000000
    and prev_close is not null and next_open is not null
    and close_price/prev_close - 1.0 >= 0.0345 and close_price/prev_close - 1.0 < 0.25
    -> n=97,604 · 평균 +0.1133% · t=8.66 (스펙 +0.113%/t=8.63/n=97,625 과 부합)
  스크립트 n=97,706 은 수동 조회 97,604 보다 102건 많다 — 2026-09-23 후보가 스냅샷
  (<=2026-09-23)에는 D+1 시가가 없어 제외되지만 라이브 DB 에는 2026-09-24 봉이 있어
  포함되기 때문이다(fetch_rows 의 end+10일 버퍼가 라이브 꼬리를 읽는다).
  days=909 은 910거래일 중 첫 데이터일(2023-01-02)이 전일종가 없음으로 유니버스에서
  빠지기 때문이다(전일종가없음 937건).
  거래정지 측정: 후보 중 다음날 시가가 0인 행이 55개다(전체의 0.056%).
  select ... and next_open = 0 (위 질의에 and next_open = 0 추가) -> 55행 — 시가 0은
  정지로 거래가 없음을 뜻하며 실제 -100% 손실이 아니다. 포함 시 전체 평균 +0.1134%,
  제외 시 +0.1699% (+0.057%p 차이). minDayChg 시뮬 K=1/K=3 은 정지 행을 픽하지 않았고
  (정지 행의 당일 최저등락률 순위 최소 3위), K=5 만 2일 픽했다. 유니버스 "기존과 동일"
  스펙을 지켜 정지 행을 제외하지 않고 disclosure 로 수치만 보고한다.

재사용: overnight_backtest 의 fetch_rows/make_row/classify_day/stats_for/variant_return/
write_json/상수(COST·MIN_CLOSE·LIMIT_CHG·SIGNIF_T) 와 entry_rule_backtest.get_conn 을
import 한다 — 일봉 로딩·유니버스·비용 로직은 수정 금지 원본 그대로다.
멱등: DB 읽기 전용. JSON 출력은 overnight_backtest.write_json 재사용(임시 파일 + os.replace
원자 덮어쓰기, chmod 0644) — 재실행 안전.
자기신고: dq_claim.record_claim 은 dq_runner_claim INSERT 가 필요해 읽기 전용과 충돌한다
(overnight_backtest 와 동일 사유). 대신 소스 수신/파서 생성/실제 저장 3분리를 claim dict 로
stderr + JSON 에 내장한다.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
from datetime import datetime

import psycopg2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from entry_rule_backtest import get_conn
from overnight_backtest import (
    COST,
    EXCLUDE_LABEL,
    LIMIT_CHG,
    MIN_CLOSE,
    SIGNIF_T,
    classify_day,
    fetch_rows,
    make_row,
    stats_for,
    variant_return,
    write_json,
)

CHG_MIN = 0.0345
CHG_BUCKETS = (
    (0.0345, 0.05, "3.45~5%"),
    (0.05, 0.08, "5~8%"),
    (0.08, 0.12, "8~12%"),
    (0.12, LIMIT_CHG, "12~25%"),
)
TV_BUCKETS = (
    (5_000_000_000.0, 10_000_000_000.0, "50~100억"),
    (10_000_000_000.0, 30_000_000_000.0, "100~300억"),
    (30_000_000_000.0, None, "300억+"),
)
KS = (1, 3, 5)
SELECTORS = {"minDayChg": "등락률 작은 순", "maxDayChg": "등락률 큰 순"}
SUPERIOR_PP = 0.0005
MIN_DD = -0.10
TRADING_DAYS_YEAR = 250
BREADTH_NOTE = ("breadth 분모 = 당일 유니버스(종가>=1,000·거래대금>=50억·전일종가 존재·"
                "상하한 제외) 행수, 분자 = 당일등락률>0 행수 · 3분위는 거래일 수 동수 분할")
EXCLUDED = dict(EXCLUDE_LABEL)
EXCLUDED["chg_low"] = "등락률<+3.45%"


def assign_terciles(values):
    """값 오름차순 순위를 3개 구간(0~2)으로 나눈다 — n<3 이면 뒷 구간이 빈다."""
    n = len(values)
    order = sorted(range(n), key=lambda i: values[i])
    out = [0] * n
    for rank, i in enumerate(order):
        out[i] = min(rank * 3 // n, 2)
    return out


def pick_k(cands, k, selector):
    """후보 중 K개 선별 — minDayChg 등락률 오름차순 / maxDayChg 내림차순, 동률 코드 오름차순.

    후보가 K보다 적으면 있는 만큼, 0건이면 빈 목록(그날 현금)."""
    if not cands or k <= 0:
        return []
    if selector == "minDayChg":
        ordered = sorted(cands, key=lambda c: (c["chg"], c["stock_code"]))
    elif selector == "maxDayChg":
        ordered = sorted(cands, key=lambda c: (-c["chg"], c["stock_code"]))
    else:
        raise ValueError("알 수 없는 선택기준: %r" % (selector,))
    return ordered[: min(k, len(ordered))]


def daily_return(picked):
    """동일가중 일수익률 = 선택 종목 S1(비용 이미 반영)의 평균. 빈 선택은 0(현금일)."""
    if not picked:
        return 0.0
    return statistics.fmean(c["s1"] for c in picked)


def sim_metrics(daily_rets, trading_days):
    """일수익률 시계열 → 연율(기하)·일간 Sharpe(√250)·최대낙폭·일승률·거래일수.

    현금일(수익 0)도 시계열에 포함한다 — 매일 100% 회전하는 오버나이트 자본곡선 그대로다.
    일승률 분모는 거래일(포지션 보유일)만 센다."""
    n = len(daily_rets)
    wins = sum(1 for r in daily_rets if r > 0)
    out = {
        "days": n,
        "trading_days": trading_days,
        "cash_days": n - trading_days,
        "win_rate": None if trading_days == 0 else wins / trading_days,
    }
    if n == 0:
        out.update(total_return=None, annual_return_geom=None, sharpe=None, max_dd=None)
        return out
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    for r in daily_rets:
        equity *= 1.0 + r
        peak = max(peak, equity)
        max_dd = min(max_dd, equity / peak - 1.0)
    out["total_return"] = equity - 1.0
    out["annual_return_geom"] = None if equity <= 0 else equity ** (TRADING_DAYS_YEAR / n) - 1.0
    out["max_dd"] = max_dd
    if n >= 2:
        sd = statistics.stdev(daily_rets)
        out["sharpe"] = None if sd == 0 else statistics.fmean(daily_rets) / sd * math.sqrt(
            TRADING_DAYS_YEAR)
    else:
        out["sharpe"] = None
    return out


def bucket_stats(cands, buckets, keyfn):
    """후보를 구간 [(lo,hi,label)] 로 나눠 각 구간 S1 통계 — lo<=x<hi (hi None=무상한)."""
    bins = [[] for _ in buckets]
    for c in cands:
        x = keyfn(c)
        for bi, (lo, hi, label) in enumerate(buckets):
            if x >= lo and (hi is None or x < hi):
                bins[bi].append(c)
                break
    out = []
    for (lo, hi, label), group in zip(buckets, bins):
        out.append({"label": label, "lo": lo, "hi": hi,
                    "stats": stats_for([c["s1"] for c in group], [1] * len(group))})
    return out


def superior_verdict(stats, overall_mean):
    """(A)(B)(C) 구간 판정: t>=1.96 이고 평균 >= 전체 평균 +0.05%p 면 우위 구간."""
    mean = stats.get("mean")
    t = stats.get("t")
    if mean is None or t is None:
        return False, "통계 불가"
    if t < SIGNIF_T:
        return False, "t<1.96"
    if mean < overall_mean + SUPERIOR_PP:
        return False, "평균<전체+0.05%p"
    return True, "우위 구간"


def run(conn, start, end, min_tv):
    """전 구간 집계 → payload dict (DB 읽기 전용 — (A)(B)(C)(D) 4축 판정 포함)."""
    rows, counter = fetch_rows(conn, start, end)
    excluded = {k: 0 for k in EXCLUDED}
    dropped = 0
    days = {}
    codes = set()
    candidates = 0
    susp_cands = 0
    for t in rows:
        row = make_row(t)
        if not start <= row["d"] <= end:
            continue
        status, reason = classify_day(row, min_tv)
        if status != "ok":
            excluded[reason] += 1
            continue
        day = days.setdefault(row["d"], {"adv": 0, "tot": 0, "cands": []})
        day["tot"] += 1
        if row["chg"] > 0:
            day["adv"] += 1
        if row["chg"] < CHG_MIN:
            excluded["chg_low"] += 1
            continue
        s1 = variant_return(row, "S1")
        if s1 is None:
            dropped += 1
            continue
        candidates += 1
        codes.add(row["stock_code"])
        susp = row["next_open"] == 0.0
        if susp:
            susp_cands += 1
        day["cands"].append({"stock_code": row["stock_code"], "chg": row["chg"],
                             "tv": row["trading_value"], "s1": s1[0], "susp": susp})
    if not days:
        return None
    ordered_days = sorted(days)
    all_cands = [c for d in ordered_days for c in days[d]["cands"]]
    overall = stats_for([c["s1"] for c in all_cands], [1] * len(all_cands))
    if overall["mean"] is None:
        return None
    chg_rows = bucket_stats(all_cands, CHG_BUCKETS, lambda c: c["chg"])
    tv_rows = bucket_stats(all_cands, TV_BUCKETS, lambda c: c["tv"])
    for r in chg_rows + tv_rows:
        r["superior"], r["verdict"] = superior_verdict(r["stats"], overall["mean"])
    breadth = [days[d]["adv"] / days[d]["tot"] for d in ordered_days]
    terc = assign_terciles(breadth)
    terc_rows = []
    for ti in range(3):
        idx = [i for i, q in enumerate(terc) if q == ti]
        pool = [c for i in idx for c in days[ordered_days[i]]["cands"]]
        bv = [breadth[i] for i in idx]
        s = stats_for([c["s1"] for c in pool], [1] * len(pool))
        row = {"tercile": ti + 1, "label": f"T{ti + 1}", "days": len(idx),
               "breadth_min": min(bv) if bv else None,
               "breadth_max": max(bv) if bv else None, "stats": s}
        row["superior"], row["verdict"] = superior_verdict(s, overall["mean"])
        terc_rows.append(row)
    combos = []
    for sel_key, sel_label in SELECTORS.items():
        for k in KS:
            daily_rets = []
            trading_days = 0
            susp_picked = 0
            for d in ordered_days:
                picked = pick_k(days[d]["cands"], k, sel_key)
                if picked:
                    trading_days += 1
                    daily_rets.append(daily_return(picked))
                    susp_picked += sum(1 for c in picked if c["susp"])
                else:
                    daily_rets.append(0.0)
            metrics = sim_metrics(daily_rets, trading_days)
            combos.append({
                "selector": sel_key, "selector_label": sel_label, "k": k,
                "metrics": metrics, "susp_picked": susp_picked,
                "dd_gate": metrics["max_dd"] is not None and metrics["max_dd"] >= MIN_DD,
            })
    ranked = sorted(combos, key=lambda c: (c["metrics"]["sharpe"] is None,
                                           -(c["metrics"]["sharpe"] or 0.0)))
    best = ranked[0]
    adopted = None
    if best["dd_gate"]:
        adopted = {"selector": best["selector"], "k": best["k"],
                   "reason": "Sharpe 최고 조합 & MaxDD>=-10%"}
    for c in combos:
        if adopted and c is best:
            c["verdict"] = "채택 후보"
        elif c is best:
            c["verdict"] = "Sharpe 1위·DD 탈락"
        else:
            c["verdict"] = "-"
    no_susp = stats_for([c["s1"] for c in all_cands if not c["susp"]],
                        [1] * sum(1 for c in all_cands if not c["susp"]))
    disclosure = {
        "suspension": {
            "candidate_rows": susp_cands,
            "overall_mean_with": overall["mean"],
            "overall_mean_without": no_susp["mean"],
            "mean_gap_pp": None if overall["mean"] is None or no_susp["mean"] is None
            else no_susp["mean"] - overall["mean"],
        }
    }
    claim = {
        "source_rows": {"market_data": counter[0]},
        "generated_rows": {"candidate_stock_days": candidates,
                           "breadth_days": len(ordered_days),
                           "portfolio_daily_series": len(ordered_days)},
        "persisted_rows": {"json": 0},
    }
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "params": {"start": start, "end": end, "min_tv": min_tv, "cost": COST,
                   "chg_min": CHG_MIN, "limit_chg": LIMIT_CHG, "min_close": MIN_CLOSE,
                   "chg_buckets": CHG_BUCKETS, "tv_buckets": TV_BUCKETS,
                   "ks": KS, "selectors": SELECTORS,
                   "superior_pp": SUPERIOR_PP, "min_dd": MIN_DD,
                   "trading_days_year": TRADING_DAYS_YEAR},
        "universe": {"days": len(ordered_days),
                     "rows_in_range": candidates + dropped + sum(excluded.values()),
                     "breadth_stock_days": sum(day["tot"] for day in days.values()),
                     "candidate_stock_days": candidates,
                     "candidate_stocks": len(codes),
                     "breadth_days": len(ordered_days),
                     "excluded": excluded,
                     "dropped": {"S1": dropped}},
        "overall": overall,
        "chg_buckets": chg_rows,
        "tv_buckets": tv_rows,
        "breadth": {"note": BREADTH_NOTE, "terciles": terc_rows},
        "portfolio": {"combos": combos, "adopted": adopted},
        "disclosure": disclosure,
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


def print_meta(payload):
    p = payload["params"]
    u = payload["universe"]
    print(f"[meta] start={p['start']} end={p['end']} days={u['days']} "
          f"rows={u['rows_in_range']:,} breadth={u['breadth_stock_days']:,} "
          f"candidates={u['candidate_stock_days']:,} stocks={u['candidate_stocks']:,} "
          f"cost={p['cost'] * 100:.2f}% chg=[+{p['chg_min'] * 100:.2f},+25)% "
          f"min_tv={p['min_tv'] / 1e8:.0f}억")


def print_excluded(payload):
    u = payload["universe"]
    parts = " ".join(f"{EXCLUDED[k]}={v:,}" for k, v in u["excluded"].items())
    print(f"[제외] {parts}")
    if u["dropped"]["S1"]:
        print(f"[출구없음] S1={u['dropped']['S1']:,}")


def print_overall(payload):
    o = payload["overall"]
    print(f"\n전체 후보 S1 (D 종가→D+1 시가, 비용 {payload['params']['cost'] * 100:.2f}% 차감): "
          f"n={o['n']:,} 평균={_p(o['mean'], 3)}% t={_t(o['t'])} 95%CI={_ci(o)} "
          f"승률={_p(o['win_rate'], 1)}%")


def print_buckets(title, rows, overall_mean):
    print(f"\n{title} (전체 평균 {overall_mean * 100:+.3f}% 대비 +0.05%p 이상 & t>=1.96 = 우위)")
    print(f"{'구간':<10}{'n':>8}{'평균ret%':>10}{'sd%':>8}{'t':>8}{'95%CI':>17}"
          f"{'승률%':>8}{'판정':>14}")
    for r in rows:
        s = r["stats"]
        print(f"{r['label']:<10}{s['n']:>8,}{_p(s['mean']):>10}{_p(s['sd']):>8}"
              f"{_t(s['t']):>8}{_ci(s):>17}{_p(s['win_rate'], 1):>8}{r['verdict']:>14}")


def print_breadth(payload):
    b = payload["breadth"]
    print(f"\n(C) 시장 국면 — D일 상승 종목 비율(breadth) 3분위 ({b['note']})")
    print(f"{'3분위':>6}{'일수':>7}{'breadth구간':>13}{'n':>8}{'평균ret%':>10}{'t':>8}"
          f"{'승률%':>8}{'판정':>14}")
    for r in b["terciles"]:
        s = r["stats"]
        br = "n/a"
        if r["breadth_min"] is not None:
            br = f"{r['breadth_min'] * 100:.1f}~{r['breadth_max'] * 100:.1f}%"
        print(f"  {r['label']:<4}{r['days']:>7}{br:>13}{s['n']:>8,}{_p(s['mean']):>10}"
              f"{_t(s['t']):>8}{_p(s['win_rate'], 1):>8}{r['verdict']:>14}")


def print_portfolio(payload):
    pf = payload["portfolio"]
    print("\n(D) 포트폴리오 시뮬 — 매일 후보 중 K개 동일가중 · 100% 회전 (현금일 수익 0 포함)")
    print(f"{'선택기준':<12}{'K':>3}{'연율%':>9}{'Sharpe':>8}{'MaxDD%':>9}{'일승률%':>8}"
          f"{'거래일':>7}{'현금일':>7}{'DD게이트':>9}{'판정':>16}")
    for c in pf["combos"]:
        m = c["metrics"]
        sh = "n/a" if m["sharpe"] is None else f"{m['sharpe']:+.2f}"
        print(f"{c['selector_label']:<12}{c['k']:>3}{_p(m['annual_return_geom'], 1):>9}"
              f"{sh:>8}{_p(m['max_dd'], 1):>9}{_p(m['win_rate'], 1):>8}"
              f"{m['trading_days']:>7}{m['cash_days']:>7}"
              f"{'O' if c['dd_gate'] else 'X':>9}{c['verdict']:>16}")
    ad = pf["adopted"]
    if ad:
        print(f"채택 후보: {ad['selector']} K={ad['k']} ({ad['reason']})")
    else:
        print("채택 후보: 없음 (Sharpe 최고 조합이 DD 게이트 탈락)")
    susp = {f"{c['selector']} K={c['k']}": c["susp_picked"] for c in pf["combos"]}
    print("정지(다음날 시가=0) 종목 픽: " + " · ".join(f"{k}={v}일" for k, v in susp.items()))


def print_disclosure(payload):
    d = payload["disclosure"]["suspension"]
    gap = "n/a" if d["mean_gap_pp"] is None else f"{d['mean_gap_pp'] * 100:+.3f}%p"
    print(f"\n[공시] 거래정지(다음날 시가=0) 후보 행 {d['candidate_rows']}건 — 시가 0은 거래가 "
          f"없음을 뜻하며 실제 -100% 손실이 아니다(보유 잠김). 전체 평균: 포함 "
          f"{_p(d['overall_mean_with'], 4)}% vs 제외 {_p(d['overall_mean_without'], 4)}% "
          f"(정지 행 제외 시 {gap} 상승). 유니버스 '기존과 동일' 스펙을 지켜 제외하지 않고 "
          f"수치만 보고한다.")


def print_judgment(payload):
    print()
    for title, rows in (("(A) 등락률 구간", payload["chg_buckets"]),
                        ("(B) 유동성 구간", payload["tv_buckets"]),
                        ("(C) breadth 3분위", payload["breadth"]["terciles"])):
        wins = [r["label"] for r in rows if r["superior"]]
        suffix = f" ({', '.join(wins)})" if wins else ""
        print(f"{title} 우위 구간: {len(wins)}/{len(rows)}{suffix}")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="R004 오버나이트 모멘텀 실행 파라미터 정련 (DB 읽기 전용)")
    ap.add_argument("--start", default="2023-01-01", help="시작일 (기본 2023-01-01)")
    ap.add_argument("--end", default="2026-09-23", help="종료일 (기본 2026-09-23)")
    ap.add_argument("--min-tv", type=float, default=5_000_000_000,
                    help="당일 거래대금 하한 원 (기본 50억)")
    ap.add_argument("--json", dest="json_path", default=None,
                    help="결과 JSON 경로(선택, 원자적 덮어쓰기)")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.start > args.end:
        print("[r004_refine] --start 가 --end 보다 늦다", file=sys.stderr)
        return 2
    if args.min_tv <= 0:
        print("[r004_refine] --min-tv 는 0보다 커야 한다", file=sys.stderr)
        return 2
    conn = get_conn()
    try:
        payload = run(conn, args.start, args.end, args.min_tv)
    except psycopg2.Error as exc:
        print(f"[r004_refine] DB 오류: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    if payload is None:
        print("[r004_refine] 구간에 market_data 행 또는 후보가 없다", file=sys.stderr)
        return 1
    print_meta(payload)
    print_excluded(payload)
    print_overall(payload)
    print_buckets("(A) 등락률 구간", payload["chg_buckets"], payload["overall"]["mean"])
    print_buckets("(B) 유동성 구간", payload["tv_buckets"], payload["overall"]["mean"])
    print_breadth(payload)
    print_portfolio(payload)
    print_disclosure(payload)
    print_judgment(payload)
    try:
        write_json(args.json_path, payload)
    except OSError as exc:
        print(f"[r004_refine] 출력 실패: {exc}", file=sys.stderr)
        return 1
    print("[claim] " + json.dumps(payload["claim"], ensure_ascii=False,
                                  separators=(",", ":")), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
