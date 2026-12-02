#!/usr/bin/env python3
"""오버나이트 백테스트 — 종가 매수 → 다음날 매도 계열을 일봉 전 구간으로 판정한다 (DB 읽기 전용).

WHY: daytrading 계열은 진입시각·선별피처·스크리너선별·청산조합 4개 축을 검증해 전부
기각됐다(exit_sweep_backtest 실측: 16조합 전부 평균ret<0, 최선 -0.05%/t=-2.15).
다음 레버는 계열 전환이다. 이 스크립트는 오버나이트(종가 D 매수 → D+1/D+5 매도)를
같은 엄격도로 일봉 전 구간에 판정한다.
판정 3조건: ①평균>0 ②t≥1.96 ③연도 3개 이상 평균>0 — 전부면 "채택 후보", 아니면 기각.

유니버스(매 D): 종가>=1,000 · 거래대금>=50억 · D 종가 존재 · D+1 봉 존재.
D 일등락률>=+25%(상한가 근처)와 <=-25%(하한가)는 매수 불가로 제외하고 건수를 센다.
전일종가가 없어 등락률을 계산할 수 없는 행(데이터 시작일 2023-01-02)도 제외·계수한다.
변형: S1 종가D→시가D+1 / S2 종가D→종가D+1 / S3 종가D→종가D+5(5거래일 보유).
비용: 매수 0.015% + 매도 0.015% + 매도 거래세 0.15% = 왕복 0.18% 차감.
안정성: D의 연도별 평균·t를 함께 낸다 — 특정 해에만 플러스면 조건 ③이 기각시킨다.
분해: D 일등락률 5분위별 S1 평균으로 모멘텀(고등락률 다음날 강함) vs 역추세 방향을 본다.

실측 근거 (2026-12-02 /usr/bin/python3 psycopg2 로 실행한 조회와 결과):
  select count(*), count(distinct stock_code), count(distinct trade_date),
         min(trade_date), max(trade_date) from market_data
    -> 3,266,116행 / 3,985종목 / 955거래일 (2023-01-02..2026-12-01)
  (스펙의 3,093,147행/910일/3,970종목은 2026-09-23 스냅샷 — 라이브는 그 뒤로 성장했다.
   기본 --end 는 스펙대로 2026-09-23 이다.)
  select count(*) from market_data where close_price is null or open_price is null
         or trading_value is null -> 0행 (종가/시가/거래대금 NULL 없음)
  window 질의 실측(2023-01-01..2023-01-06 버퍼, 32,991행): 2023-01-02 행은 prev_close
  NULL(데이터 시작일), 종목 마지막 행(950220 2023-01-16)은 next_open NULL
  -> "D+1 봉 없음" 제외 경로가 실제 데이터에서 발생함을 확인했다.

재사용: entry_rule_backtest 의 get_conn(POSTGRES_* 환경변수, 없으면 명확히 종료)을
import 한다. 분봉 전용 함수(fetch_daily/stream_minutes 등)는 일봉 판정과 결이 달라
재사용하지 않는다.
멱등: DB 읽기 전용(쓰기 없음), JSON 출력은 임시 파일 + os.replace 원자 덮어쓰기
(재실행 안전). mkstemp 는 0600 권한을 만들므로 os.chmod 0644 후 교체한다 — 0600
산출물을 다른 사용자/컨테이너가 읽지 못하는 사고(기존 산출물 실측)를 막기 위함이다.
자기신고: dq_claim.record_claim 은 dq_runner_claim INSERT 가 필요해 DB 쓰기 금지와
충돌한다(entry_rule_backtest 와 동일한 사유). 대신 소스 수신/파서 생성/실제 저장
3분리를 claim dict 로 stderr + JSON 에 내장한다.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import tempfile
from datetime import datetime

import psycopg2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from entry_rule_backtest import get_conn

MIN_CLOSE = 1000.0
LIMIT_CHG = 0.25
COST = 0.0018
SIGNIF_T = 1.96
MIN_POS_YEARS = 3
VARIANTS = ("S1", "S2", "S3")
HOLD_DAYS = {"S1": 1, "S2": 1, "S3": 5}
VARIANT_LABEL = {
    "S1": "S1 종가D→시가D+1",
    "S2": "S2 종가D→종가D+1",
    "S3": "S3 종가D→종가D+5",
}
EXCLUDE_LABEL = {
    "no_close": "종가없음",
    "close_low": "종가<1,000",
    "tv_low": "거래대금<하한",
    "no_next_day": "D+1봉없음",
    "no_prev_close": "전일종가없음(등락률미상)",
    "chg_up": "일등락률>=+25%",
    "chg_down": "일등락률<=-25%",
}


def trade_return(entry_px, exit_px, cost=COST):
    return exit_px / entry_px - 1.0 - cost


def make_row(t):
    """조회 튜플 -> D일 계산용 행 — 전일종가/미래가 4종은 NULL 허용, chg 는 여기서 계산."""
    code, d, close, tv, prev_close, next_open, next_close, close_d5 = t
    return {
        "stock_code": code,
        "d": d,
        "close": float(close),
        "trading_value": tv,
        "prev_close": None if prev_close is None else float(prev_close),
        "next_open": None if next_open is None else float(next_open),
        "next_close": None if next_close is None else float(next_close),
        "close_d5": None if close_d5 is None else float(close_d5),
        "chg": None if prev_close is None else float(close) / float(prev_close) - 1.0,
        "has_next": next_open is not None,
    }


def classify_day(row, min_tv):
    """D일 후보 행 -> ('ok', None) 또는 ('excluded', 사유) — 첫 실패 조건이 사유다."""
    if row["close"] is None:
        return "excluded", "no_close"
    if row["close"] < MIN_CLOSE:
        return "excluded", "close_low"
    if row["trading_value"] is None or row["trading_value"] < min_tv:
        return "excluded", "tv_low"
    if not row["has_next"]:
        return "excluded", "no_next_day"
    if row["chg"] is None:
        return "excluded", "no_prev_close"
    if row["chg"] >= LIMIT_CHG:
        return "excluded", "chg_up"
    if row["chg"] <= -LIMIT_CHG:
        return "excluded", "chg_down"
    return "ok", None


def variant_return(row, variant):
    """(수익률, 보유일) — 출구 가격이 없으면 None (S3 의 D+5 종가 부재가 실재한다)."""
    entry = row["close"]
    if variant == "S1":
        if row["next_open"] is None:
            return None
        return trade_return(entry, row["next_open"]), HOLD_DAYS["S1"]
    if variant == "S2":
        if row["next_close"] is None:
            return None
        return trade_return(entry, row["next_close"]), HOLD_DAYS["S2"]
    if row["close_d5"] is None:
        return None
    return trade_return(entry, row["close_d5"]), HOLD_DAYS["S3"]


def stats_for(rets, holds):
    """수익률·보유일 목록 -> n/평균/sd/t/95%CI/승률/평균보유일 (비율은 0~1 소수)."""
    n = len(rets)
    out = {"n": n}
    if n == 0:
        out.update(mean=None, sd=None, t=None, ci_lo=None, ci_hi=None,
                   win_rate=None, hold_mean=None)
        return out
    mean = statistics.fmean(rets)
    out["mean"] = mean
    out["win_rate"] = sum(1 for r in rets if r > 0) / n
    out["hold_mean"] = statistics.fmean(holds)
    if n >= 2:
        sd = statistics.stdev(rets)
        se = sd / math.sqrt(n)
        out.update(sd=sd, t=(mean / se if se > 0 else None),
                   ci_lo=mean - SIGNIF_T * se, ci_hi=mean + SIGNIF_T * se)
    else:
        out.update(sd=None, t=None, ci_lo=None, ci_hi=None)
    return out


def judge(stats, yearly_means):
    """판정 3조건: ①평균>0 ②t≥1.96 ③연도 3개 이상 평균>0 — 전부면 채택 후보."""
    mean = stats.get("mean")
    t = stats.get("t")
    pos_years = sum(1 for m in yearly_means.values() if m is not None and m > 0)
    flags = {
        "mean_gt0": mean is not None and mean > 0,
        "t_signif": t is not None and t >= SIGNIF_T,
        "years_pos_3plus": pos_years >= MIN_POS_YEARS,
    }
    return ("채택 후보" if all(flags.values()) else "기각"), flags, pos_years


def assign_quintiles(chgs):
    """등락률 오름차순 순위를 5개 구간(0~4)으로 나눈다 — n<5 면 뒷 구간이 빈다."""
    n = len(chgs)
    order = sorted(range(n), key=lambda i: chgs[i])
    out = [0] * n
    for rank, i in enumerate(order):
        out[i] = min(rank * 5 // n, 4)
    return out


def quintile_summary(chgs, rets):
    """D 일등락률 5분위(오름차순)별 S1 수익률 통계와 방향(모멘텀/역추세)."""
    qs = assign_quintiles(chgs)
    bins = [[[], []] for _ in range(5)]
    for i, q in enumerate(qs):
        bins[q][0].append(chgs[i])
        bins[q][1].append(rets[i])
    rows = []
    for q, (b_chg, b_ret) in enumerate(bins):
        s = stats_for(b_ret, [1] * len(b_ret))
        rows.append({
            "quintile": q + 1,
            "n": len(b_chg),
            "chg_min": min(b_chg) if b_chg else None,
            "chg_max": max(b_chg) if b_chg else None,
            "mean": s["mean"],
            "t": s["t"],
        })
    lo = rows[0]["mean"] if rows else None
    hi = rows[-1]["mean"] if rows else None
    if lo is None or hi is None or len(rows) < 2:
        direction = "n/a"
    elif hi > lo:
        direction = "모멘텀(고등락률 다음날 강함)"
    elif hi < lo:
        direction = "역추세(고등락률 다음날 약함)"
    else:
        direction = "무관"
    return rows, direction


def fetch_rows(conn, start, end):
    """조회 스트림 — (종목,일,종가,거래대금,전일종가,다음시가,다음종가,D+5종가).

    WHERE 는 [start-10일, end+10일] 버퍼: 전일종가와 S3 의 D+5 출구를 위해 필요하고
    D가 [start,end] 밖인 행은 run 이 버린다. 서버 커서 fetchmany 로 전체 행을
    클라이언트 메모리에 올리지 않는다.
    """
    counter = [0]

    def gen():
        cur = conn.cursor(name="overnight_bt")
        cur.itersize = 50000
        cur.execute(
            "select stock_code, trade_date::text, close_price, trading_value, "
            "lag(close_price) over w as prev_close, "
            "lead(open_price, 1) over w as next_open, "
            "lead(close_price, 1) over w as next_close, "
            "lead(close_price, 5) over w as close_d5 "
            "from market_data "
            "where trade_date between (%s::date - interval '10 days') "
            "and (%s::date + interval '10 days') "
            "window w as (partition by stock_code order by trade_date) "
            "order by stock_code, trade_date", (start, end))
        while True:
            batch = cur.fetchmany(50000)
            if not batch:
                break
            for t in batch:
                counter[0] += 1
                yield t
        cur.close()

    return gen(), counter


def run(conn, start, end, min_tv):
    """전 구간 집계 -> payload dict (읽기 전용, 판정·안정성·분해 포함)."""
    rows, counter = fetch_rows(conn, start, end)
    excluded = {k: 0 for k in EXCLUDE_LABEL}
    dropped = {v: 0 for v in VARIANTS}
    rets_vy = {}
    holds_vy = {}
    chgs_s1 = []
    s1_rets = []
    codes = set()
    days = set()
    eligible = 0
    for t in rows:
        row = make_row(t)
        if not start <= row["d"] <= end:
            continue
        days.add(row["d"])
        status, reason = classify_day(row, min_tv)
        if status != "ok":
            excluded[reason] += 1
            continue
        s1 = variant_return(row, "S1")
        if s1 is None:
            dropped["S1"] += 1
            continue
        eligible += 1
        codes.add(row["stock_code"])
        year = row["d"][:4]
        rets_vy.setdefault(("S1", year), []).append(s1[0])
        holds_vy.setdefault(("S1", year), []).append(s1[1])
        chgs_s1.append(row["chg"])
        s1_rets.append(s1[0])
        for v in ("S2", "S3"):
            r = variant_return(row, v)
            if r is None:
                dropped[v] += 1
                continue
            rets_vy.setdefault((v, year), []).append(r[0])
            holds_vy.setdefault((v, year), []).append(r[1])
    if not days:
        return None
    years = sorted({y for (_, y) in rets_vy})
    variants_out = {}
    for v in VARIANTS:
        yearly = {}
        all_rets = []
        all_holds = []
        for y in years:
            rs = rets_vy.get((v, y), [])
            hs = holds_vy.get((v, y), [])
            yearly[y] = stats_for(rs, hs)
            all_rets.extend(rs)
            all_holds.extend(hs)
        overall = stats_for(all_rets, all_holds)
        verdict, flags, pos_years = judge(overall, {y: yearly[y]["mean"] for y in years})
        variants_out[v] = {
            "label": VARIANT_LABEL[v],
            "stats": overall,
            "yearly": yearly,
            "years": years,
            "verdict": verdict,
            "flags": flags,
            "pos_years": pos_years,
        }
    qrows, qdir = quintile_summary(chgs_s1, s1_rets)
    claim = {
        "source_rows": {"market_data": counter[0]},
        "generated_rows": {"eligible_stock_days": eligible,
                           **{v: variants_out[v]["stats"]["n"] for v in VARIANTS}},
        "persisted_rows": {"json": 0},
    }
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "params": {"start": start, "end": end, "min_tv": min_tv,
                   "cost": COST, "limit_chg": LIMIT_CHG, "min_close": MIN_CLOSE},
        "universe": {"days": len(days),
                     "rows_in_range": eligible + sum(excluded.values()),
                     "eligible_stock_days": eligible,
                     "eligible_stocks": len(codes),
                     "excluded": excluded,
                     "dropped": dropped},
        "variants": variants_out,
        "quintiles_s1": {"direction": qdir, "rows": qrows},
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
          f"rows={u['rows_in_range']:,} eligible={u['eligible_stock_days']:,} "
          f"stocks={u['eligible_stocks']:,} cost={p['cost'] * 100:.2f}% "
          f"limit_chg=±{p['limit_chg'] * 100:g}% min_close={p['min_close']:,.0f} "
          f"min_tv={p['min_tv'] / 1e8:.0f}억")


def print_excluded(payload):
    u = payload["universe"]
    parts = " ".join(f"{EXCLUDE_LABEL[k]}={v:,}" for k, v in u["excluded"].items())
    drops = " ".join(f"{v}={n:,}" for v, n in u["dropped"].items())
    print(f"[제외] {parts}")
    print(f"[출구없음] {drops}")


def print_variants(payload):
    head = (f"{'변형':<18}{'n':>9}{'평균ret%':>10}{'sd%':>8}{'t':>8}"
            f"{'95%CI':>17}{'승률%':>8}{'보유일':>7}{'판정':>10}")
    print(head)
    for v in VARIANTS:
        row = payload["variants"][v]
        s = row["stats"]
        hold_c = "n/a" if s["hold_mean"] is None else f"{s['hold_mean']:.1f}"
        print(f"{row['label']:<18}{s['n']:>9,}{_p(s['mean']):>10}{_p(s['sd']):>8}"
              f"{_t(s['t']):>8}{_ci(s):>17}{_p(s['win_rate'], 1):>8}"
              f"{hold_c:>7}{row['verdict']:>10}")


def print_yearly(payload):
    for v in VARIANTS:
        row = payload["variants"][v]
        nyr = len(row["years"])
        print(f"\n연도별 안정성 {row['label']} "
              f"(평균>0 연도 {row['pos_years']}/{nyr}, 필요 {MIN_POS_YEARS}개 이상):")
        for y in row["years"]:
            s = row["yearly"][y]
            print(f"  {y} n={s['n']:,} 평균={_p(s['mean'])}% t={_t(s['t'])}")


def print_quintiles(payload):
    q = payload["quintiles_s1"]
    print("\n분해: D 일등락률 5분위별 S1 평균ret (등락률 오름차순)")
    print(f"{'5분위':>6}{'n':>9}{'등락률구간%':>15}{'S1평균ret%':>13}{'t':>8}")
    for r in q["rows"]:
        rng = "n/a"
        if r["chg_min"] is not None:
            rng = f"{r['chg_min'] * 100:+.2f}~{r['chg_max'] * 100:+.2f}"
        print(f"  Q{r['quintile']:<4}{r['n']:>9}{rng:>15}{_p(r['mean']):>13}"
              f"{_t(r['t']):>8}")
    print(f"방향: {q['direction']}")


def print_judgment(payload):
    print()
    for v in VARIANTS:
        row = payload["variants"][v]
        f = row["flags"]
        nyr = len(row["years"])
        print(f"판정: {row['label']} → {row['verdict']} "
              f"[평균>0 {'O' if f['mean_gt0'] else 'X'} · "
              f"t≥1.96 {'O' if f['t_signif'] else 'X'} · "
              f"연도 {row['pos_years']}/{nyr}]")
    adopt = [v for v in VARIANTS
             if payload["variants"][v]["verdict"] == "채택 후보"]
    suffix = f" ({', '.join(adopt)})" if adopt else ""
    print(f"채택 후보: {len(adopt)}/{len(VARIANTS)}{suffix}")


def write_json(path, payload):
    if not path:
        return 0
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".overnight_backtest_", suffix=".tmp", dir=d)
    os.chmod(tmp, 0o644)
    payload["claim"]["persisted_rows"]["json"] = 1
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return 1


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="오버나이트 백테스트 — 종가 매수→다음날 매도 3변형 판정(DB 읽기 전용)")
    ap.add_argument("--start", default="2023-01-01", help="시작일 (기본 2023-01-01)")
    ap.add_argument("--end", default="2026-09-23", help="종료일 (기본 2026-09-23)")
    ap.add_argument("--min-tv", type=float, default=5_000_000_000,
                    help="당일 거래대금 하한 원 (기본 50억)")
    ap.add_argument("--json", dest="json_path", default=None,
                    help="결과 JSON 경로(선택)")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.start > args.end:
        print("[overnight] --start 가 --end 보다 늦다", file=sys.stderr)
        return 2
    if args.min_tv <= 0:
        print("[overnight] --min-tv 는 0보다 커야 한다", file=sys.stderr)
        return 2
    conn = get_conn()
    try:
        payload = run(conn, args.start, args.end, args.min_tv)
    except psycopg2.Error as exc:
        print(f"[overnight] DB 오류: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    if payload is None:
        print("[overnight] 구간에 market_data 행이 없다", file=sys.stderr)
        return 1
    print_meta(payload)
    print_excluded(payload)
    print_variants(payload)
    print_yearly(payload)
    print_quintiles(payload)
    print_judgment(payload)
    try:
        write_json(args.json_path, payload)
    except OSError as exc:
        print(f"[overnight] 출력 실패: {exc}", file=sys.stderr)
        return 1
    print("[claim] " + json.dumps(payload["claim"], ensure_ascii=False,
                                  separators=(",", ":")), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
