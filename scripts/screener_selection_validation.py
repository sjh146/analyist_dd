#!/usr/bin/env python3
"""스크리너 선별 검증 — top20 선별이 유니버스보다 나은가를 과거 분봉으로 판정한다 (DB 읽기 전용).

WHY: 단타 파이프라인 검증의 마지막 연결고리. 지금까지 진입 시각 4종 기각
(entry_rule_backtest.py), 선별 피처 5종 기각(selection_edge_backtest.py), 유니버스
기대값 -0.08%(작업 지시 실측)로 판정됐고, 남은 질문은 "스크리너가 고른 20종목"이
유니버스(전체 유동성 종목)보다 나은가다. 라이브 판정은 +0.3%p 확인에 43거래일이
걸리므로(entry_rule_backtest.py docstring), 같은 질문을 과거 분봉 재현으로 수 분
안에 판정한다.

구조(2단계):
  --collect [--days 26]: signal_date D 마다 스크리너를 그날짜 기준으로 재실행해
    reports/hist_screener/<D>.json 으로 보존한다. D 의 후보는 D+1 세션에 매매되므로
    (피드 signal_date 규약) D+1 분봉이 없는 최신 거래일은 제외한다. 이미 유효한
    파일이 있으면 건너뛰고(재개 가능·중복 무시), 손상 파일은 삭제 후 재수집하고,
    실패한 날짜는 collect.log 에 기록하고 계속한다.
  --evaluate [--days 26]: hist JSON 의 top20 코드를 D+1 분봉에서 R0 진입(09:10 이후
    첫 봉 종가) · 손절 0.75% · 목표 5% · 15:20 시간청산 · 비용 0.18% 로 시뮬하고,
    같은 D+1 세션의 유니버스 전체(전일 거래대금 50억+ & 분봉 존재)와 비교한다.
    판정: 차이 >= +0.2%p AND |차이 t| >= 1.96 → "선별 엣지 있음", 아니면 "없음".

레짐 게이트를 끄는 이유(WHY): daytrading_screener 의 --regime-block 은 data/state/
market_regime.json 을 읽는데 그 파일의 asof 는 **오늘**이다(실측: asof=2026-12-02).
과거 signal_date 에 오늘의 레짐 상태를 적용하는 것은 미래정보 오염이고, risk_off 인
날 수집하면 26일 전량이 빈 items 로 저장돼 검증이 조용히 0건이 된다(스크리너는
state==risk_off + asof=오늘/직전거래일이면 빈 JSON 을 저장한다). 선별 품질 자체가
검증 대상이므로 --regime-block off 로 고정한다.

실측 근거 (2026-12-02 /usr/bin/python3 psycopg2 로 실행한 조회와 결과):
  SELECT count(distinct trade_date), min(trade_date), max(trade_date) FROM market_data
    -> 955거래일 / 2023-01-02..2026-12-01
  SELECT count(distinct trade_date), min(trade_date), max(trade_date) FROM minute_bars_unified
    -> 26거래일 / 2026-09-23..2026-12-01 (D+1 시뮬의 커버리지 창)
  SELECT trade_date::text FROM (SELECT DISTINCT trade_date FROM market_data ORDER BY
    trade_date DESC LIMIT 3) t ORDER BY trade_date -> 2026-11-27, 2026-11-30, 2026-12-01
    -> --days 2 의 signal_date = [2026-11-27, 2026-11-30] (최신일 2026-12-01 은 D+1
    분봉이 아직 없어 제외), D+1 = [2026-11-30, 2026-12-01] 둘 다 분봉 커버리지 안
  SELECT count(*) FROM market_data WHERE trade_date = %s AND trading_value >= 5000000000
    -> 2026-11-27: 537종목 / 2026-11-30: 567종목 (유니버스의 전일 거래대금 후보)
  cat data/state/market_regime.json -> {"asof": "2026-12-02", "state": "risk_on"}
  scripts/day_trading_engine/providers.py resolve_signal_date (L108-126 소스 확인):
    MAX(trade_date) WHERE trade_date <= %s -> 거래일 D 를 넘기면 signal_date=D 그대로,
    이력 조회도 D 까지로 잘린다(미래정보 없음)
  SELECT DISTINCT stock_code FROM minute_bars_unified LIMIT 3 -> 6자리 코드
    (market_data·stocks 와 동일 포맷 — top20 코드를 그대로 분봉 키로 쓴다)
  SELECT count(distinct stock_code) FROM minute_bars_unified WHERE trade_date = %s
    -> 2026-11-30: 393종목 / 2026-12-01: 356종목 — 일별 분봉 커버리지가 유니버스
    후보(537~567종목)보다 좁아 top20 중 분봉 없는 코드가 생긴다(아래 검증 실행 결과).

검증 실행 결과 (2026-12-02 이 스크립트로 직접 실행한 출력):
  collect --days 2 -> signal_date=[2026-11-27, 2026-11-30] 각각 ok items=20
    elapsed=2.7~2.8s, items 의 signal_date 전부 요청 날짜와 일치. 재실행 시
    skip 2건(멱등 확인), collect.log 에 ok/skip 라인 append 확인.
  evaluate --days 2 -> top20 n=17 (top_pairs=40 중 no_bars=23: D+1 분봉에 없는 코드,
    11-27->11-30 13건·11-30->12-01 10건 — 위 일별 커버리지 실측과 정합) ·
    universe n=359 · top20 +0.70% vs universe +0.41% · 차이 +0.29%p (t=+0.38)
    -> "선별 엣지 없음". 2일 표본은 스모크용이고, 26일 본판정은 오케스트레이터가
    collect --days 26 → evaluate --days 26 으로 돌린다.

스크리너 실행(프로덕션 파라미터 그대로 + --regime-block off):
  /usr/bin/python3 scripts/daytrading_screener.py --date <D> --top-n 20
      --min-trading-value 5000000000 --min-atr-pct 4.75 --max-atr-pct 10.3
      --json-out reports/hist_screener/<D>.json --output reports/hist_screener/<D>.csv

재사용: entry_rule_backtest 의 get_conn/select_entry/simulate_exit/trade_return/
compute_stats/stream_minutes/dedupe_sorted/fetch_daily/SIGNIF_T/STOP_PCT/TARGET_PCT/
COST/TIME_EXIT_TM 을 import 한다(복사 없음). 유니버스 정의(전일 거래대금 50억+ &
분봉 존재)와 시뮬 규칙도 entry_rule_backtest 와 동일하다.

멱등: 이 스크립트 자체의 DB 쓰기는 0(읽기 전용). collect 는 산출물 존재 시 건너뜀,
손상 파일은 삭제 후 재수집(DELETE 후 적재). evaluate 산출 JSON 은 임시 파일 + rename
원자 덮어쓰기이고 mkstemp 0600 을 0644 로 올린다(컨테이너 산출물 chmod 실측 메모리).
스크리너 subprocess 는 자체 규약대로 dq_runner_claim 자기신고 1행을 남긴다(프로덕션
동작 그대로 — --dry-run 은 JSON 산출까지 꺼서 쓸 수 없다).

자기신고: dq_claim.record_claim 은 dq_runner_claim INSERT 가 필요해 "DB 쓰기 금지"와
충돌한다(entry_rule_backtest.py 문서화와 동일 판단). 소스 수신/파서 생성/실제 저장
3분리를 claim dict 로 stderr + JSON 에 내장한다.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime

import psycopg2

import entry_rule_backtest as eb

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HIST_DIR = os.path.join(REPO, "reports", "hist_screener")
COLLECT_LOG = os.path.join(HIST_DIR, "collect.log")
OUT_JSON = os.path.join(REPO, "reports", "screener_selection_validation.json")
SCREENER_PY = "/usr/bin/python3"
MIN_TV = 5_000_000_000
MIN_DIFF = 0.002
SCREENER_TIMEOUT_SEC = 900


def next_trading_day(trading_days, day):
    """오름차순 거래일 목록에서 day 의 다음 거래일 — 없거나 목록 밖이면 None."""
    for i, d in enumerate(trading_days):
        if d == day:
            return trading_days[i + 1] if i + 1 < len(trading_days) else None
    return None


def select_signal_dates(trading_days, minute_days, days):
    """"D+1 분봉이 존재하는" 최근 signal_date 를 최대 days 개 골라 오름차순 반환.

    D 의 후보는 D+1 세션에 매매되므로 D+1(다음 거래일)이 minute_days 에 없는
    signal_date 는 평가 불가능이라 제외한다.
    """
    mset = set(minute_days)
    out = []
    for d in reversed(trading_days):
        nxt = next_trading_day(trading_days, d)
        if nxt is not None and nxt in mset:
            out.append(d)
        if len(out) >= days:
            break
    return list(reversed(out))


def parse_top_codes(payload, expected_date=None):
    """스크리너 JSON payload -> (중복 제거 코드 리스트, items 수, 배제 항목 수).

    배제 사유: item 이 dict 아님, stock_code 가 str 아님/공백, signal_date 가
    expected_date 와 다름. expected_date 가 None 이면 날짜 대조를 하지 않는다.
    """
    items = payload.get("items")
    if not isinstance(items, list):
        return [], 0, 0
    codes = []
    seen = set()
    bad = 0
    for it in items:
        if not isinstance(it, dict):
            bad += 1
            continue
        if expected_date is not None and str(it.get("signal_date")) != expected_date:
            bad += 1
            continue
        code = it.get("stock_code")
        if not isinstance(code, str) or not code.strip():
            bad += 1
            continue
        c = code.strip()
        if c not in seen:
            seen.add(c)
            codes.append(c)
    return codes, len(items), bad


def two_sample_diff(rets_a, rets_b):
    """두 표본 평균 차이(Welch two-sample, 등분산 가정 없음).

    반환 (diff, t, ci_lo, ci_hi). 어느 쪽이든 n<2 거나 표준오차 0 이면 전부 None.
    """
    if len(rets_a) < 2 or len(rets_b) < 2:
        return None, None, None, None
    ma = statistics.fmean(rets_a)
    mb = statistics.fmean(rets_b)
    se = math.sqrt(statistics.variance(rets_a) / len(rets_a)
                   + statistics.variance(rets_b) / len(rets_b))
    if se <= 0:
        return None, None, None, None
    diff = ma - mb
    t = diff / se
    return diff, t, diff - eb.SIGNIF_T * se, diff + eb.SIGNIF_T * se


def judge_selection(diff, diff_t):
    """차이(%p, 소수)와 차이 t -> 판정. diff>=+0.2%p 이고 |t|>=1.96 이면 "선별 엣지 있음"."""
    if diff is None or diff_t is None:
        return "선별 엣지 없음"
    if diff >= MIN_DIFF and abs(diff_t) >= eb.SIGNIF_T:
        return "선별 엣지 있음"
    return "선별 엣지 없음"


def sim_r0(bars):
    """R0 시뮬 1건 -> (수익률, 보유 봉수, 청산 사유) 또는 None.

    진입 09:10 이후 첫 봉 종가, 손절 0.75% · 목표 5% · 15:20 시간청산 · 비용 0.18%
    (entry_rule_backtest 기본값 그대로).
    """
    sel = eb.select_entry(bars, "R0")
    if sel is None:
        return None
    idx, entry_px = sel
    ex = eb.simulate_exit(bars, idx, entry_px)
    if ex is None:
        return None
    ex_idx, exit_px, reason = ex
    return eb.trade_return(entry_px, exit_px), ex_idx - idx, reason


def trading_days(conn):
    """market_data 전체 거래일(오름차순 str 목록)."""
    cur = conn.cursor()
    cur.execute("select distinct trade_date::text from market_data order by trade_date")
    rows = [r[0] for r in cur.fetchall()]
    cur.close()
    return rows


def minute_days(conn):
    """minute_bars_unified 의 거래일 집합 — D+1 분봉 커버리지 판단용."""
    cur = conn.cursor()
    cur.execute(
        "select distinct trade_date::text from minute_bars_unified order by trade_date")
    rows = {r[0] for r in cur.fetchall()}
    cur.close()
    return rows


def hist_path(date):
    return os.path.join(HIST_DIR, f"{date}.json")


def load_hist(path):
    """hist JSON 읽기 -> (payload | None, 사유). items 가 list 인 것까지 확인한다."""
    try:
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
    except FileNotFoundError:
        return None, "파일 없음"
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"파일 손상({type(exc).__name__})"
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return None, "items 없음"
    return payload, ""


def append_log(line):
    with open(COLLECT_LOG, "a", encoding="utf-8") as fh:
        fh.write(f"{datetime.now().isoformat(timespec='seconds')} {line}\n")


def run_screener_once(date, path):
    """signal_date 의 스크리너 실행 -> (성공 여부, items 수, 사유 메시지).

    산출물은 --json-out 계약 그대로 <path>(+같은 접두사 .csv)에 저장된다. 레짐
    게이트는 위 docstring 이유로 off. 실패는 예외로 올리지 않고 (성공 여부=False,
    사유)로 돌려준다 — collect 가 기록하고 계속한다.
    """
    csv_path = path[:-5] + ".csv"
    cmd = [SCREENER_PY, "scripts/daytrading_screener.py", "--date", date,
           "--top-n", "20", "--min-trading-value", "5000000000",
           "--min-atr-pct", "4.75", "--max-atr-pct", "10.3",
           "--regime-block", "off", "--json-out", path, "--output", csv_path]
    try:
        proc = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True,
                              timeout=SCREENER_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        return False, 0, f"timeout>{SCREENER_TIMEOUT_SEC}s"
    except OSError as exc:
        return False, 0, f"실행 실패({type(exc).__name__}: {exc})"
    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or "").strip().splitlines()[-3:])
        return False, 0, f"exit={proc.returncode} stderr={tail}"
    payload, reason = load_hist(path)
    if payload is None:
        return False, 0, f"json-out 검증 실패({reason})"
    dates = sorted({str(it.get("signal_date")) for it in payload["items"]
                    if isinstance(it, dict)})
    return True, len(payload["items"]), f"signal_date={dates}"


def collect(conn, days):
    """최근 N개 평가 가능 signal_date 에 대해 스크리너를 재실행해 hist JSON 을 보존한다.

    이미 유효한 파일이 있으면 건너뛰고(재개 가능), 손상 파일은 삭제 후 재수집한다.
    실패한 날짜는 collect.log 에 기록하고 계속한다. 요청한 날짜가 전부 실패하면
    None(exit 1), 일부라도 성공/스킵이면 요약 dict 를 돌려준다.
    """
    dates = select_signal_dates(trading_days(conn), minute_days(conn), days)
    if not dates:
        print("[collect] 평가 가능 signal_date 없음 — D+1 분봉이 없는 날뿐이다",
              file=sys.stderr)
        return None
    os.makedirs(HIST_DIR, exist_ok=True)
    ok, skip, fail = [], [], []
    source_items = 0
    for d in dates:
        path = hist_path(d)
        payload, reason = load_hist(path)
        if payload is not None:
            n = len(payload["items"])
            source_items += n
            skip.append(d)
            append_log(f"{d} skip items={n} 파일 존재")
            print(f"[collect] {d} skip (items={n})")
            continue
        if reason != "파일 없음":
            append_log(f"{d} 재수집 사유={reason}")
            print(f"[collect] {d} 재수집 ({reason})", file=sys.stderr)
            os.remove(path)
        t0 = time.monotonic()
        okc, n_items, msg = run_screener_once(d, path)
        elapsed = time.monotonic() - t0
        if okc:
            ok.append(d)
            source_items += n_items
            append_log(f"{d} ok items={n_items} elapsed={elapsed:.1f}s {msg}")
            print(f"[collect] {d} ok items={n_items} elapsed={elapsed:.1f}s {msg}")
        else:
            fail.append((d, msg))
            append_log(f"{d} fail {msg}")
            print(f"[collect] {d} fail {msg}", file=sys.stderr)
    claim = {"source_rows": {"screener_items": source_items},
             "generated_rows": {"hist_files_written": len(ok)},
             "persisted_rows": {"hist_files_on_disk": len(ok) + len(skip)}}
    print("[claim] " + json.dumps(claim, ensure_ascii=False, separators=(",", ":")),
          file=sys.stderr)
    print(f"[collect] 요약: dates={len(dates)} ok={len(ok)} skip={len(skip)} fail={len(fail)}")
    if not ok and not skip:
        return None
    return {"signal_dates": dates, "ok": ok, "skip": skip, "fail": fail}


def _finish_stock_day(bars, key, daily, top_keys, top_bars,
                      uni_rets, uni_holds, uni_reasons, per_day, counters):
    """(종목,일) 분봉 완성 시: top20 대상이면 보존, 유니버스 자격이면 R0 시뮬 수집."""
    if key in top_keys:
        top_bars[key] = bars
    row = daily.get(key)
    if row is None or row["prev_tv"] is None or row["prev_tv"] < MIN_TV:
        return
    counters["eligible"] += 1
    res = sim_r0(bars)
    if res is None:
        return
    ret, hold, reason = res
    uni_rets.append(ret)
    uni_holds.append(hold)
    uni_reasons.append(reason)
    counters["traded_uni"] += 1
    per_day[key[1]]["uni_rets"].append(ret)


def evaluate(conn, days):
    """hist top20 vs 유니버스 D+1 시뮬 -> 통계·차이·판정. 산출 JSON 을 저장한다."""
    trading = trading_days(conn)
    dates = select_signal_dates(trading, minute_days(conn), days)
    if not dates:
        print("[evaluate] 평가 가능 signal_date 없음", file=sys.stderr)
        return None
    hist = {}
    missing = []
    hist_items = 0
    for d in dates:
        payload, reason = load_hist(hist_path(d))
        if payload is None:
            missing.append({"signal_date": d, "reason": reason})
            continue
        codes, n_items, bad = parse_top_codes(payload, d)
        hist_items += n_items
        hist[d] = {"codes": codes, "n_bad": bad}
        if bad:
            print(f"[evaluate] {d} 배제 항목 {bad}건 (코드 누락/날짜 불일치)", file=sys.stderr)
    if not hist:
        print("[evaluate] 사용 가능한 hist JSON 없음 — collect 먼저 실행", file=sys.stderr)
        return None
    if missing:
        print(f"[evaluate] hist 파일 없음 {len(missing)}건: "
              f"{[m['signal_date'] for m in missing]}", file=sys.stderr)
    eval_dates = sorted({next_trading_day(trading, d) for d in hist})
    td_sig = {next_trading_day(trading, d): d for d in hist}
    top_keys = {}
    for d in sorted(hist):
        td = next_trading_day(trading, d)
        for code in hist[d]["codes"]:
            top_keys[(code, td)] = d
    daily, daily_fetched = eb.fetch_daily(conn, eval_dates)
    uni_rets, uni_holds, uni_reasons = [], [], []
    top_bars = {}
    per_day = {td: {"top_rets": [], "uni_rets": []} for td in eval_dates}
    counters = {"minute_stock_days": 0, "eligible": 0, "traded_uni": 0}
    cur_key = None
    bars = []
    rows, counter = eb.stream_minutes(conn, eval_dates)
    for code, d, tm, close in eb.dedupe_sorted(rows):
        if close is None:
            continue
        key = (code, d)
        if key != cur_key:
            if bars:
                _finish_stock_day(bars, cur_key, daily, top_keys, top_bars,
                                  uni_rets, uni_holds, uni_reasons, per_day, counters)
            cur_key = key
            bars = []
        bars.append((tm, float(close)))
    if bars:
        _finish_stock_day(bars, cur_key, daily, top_keys, top_bars,
                          uni_rets, uni_holds, uni_reasons, per_day, counters)
    top_rets, top_holds, top_reasons = [], [], []
    top_no_bars = 0
    top_no_sim = 0
    for key in sorted(top_keys):
        b = top_bars.get(key)
        if not b:
            top_no_bars += 1
            continue
        res = sim_r0(b)
        if res is None:
            top_no_sim += 1
            continue
        ret, hold, reason = res
        top_rets.append(ret)
        top_holds.append(hold)
        top_reasons.append(reason)
        per_day[key[1]]["top_rets"].append(ret)
    top_stats = eb.compute_stats(top_rets, top_holds, top_reasons)
    uni_stats = eb.compute_stats(uni_rets, uni_holds, uni_reasons)
    diff, diff_t, ci_lo, ci_hi = two_sample_diff(top_rets, uni_rets)
    per_day_out = []
    for td in sorted(per_day):
        t = per_day[td]["top_rets"]
        u = per_day[td]["uni_rets"]
        per_day_out.append({
            "signal_date": td_sig[td],
            "trade_date": td,
            "n_top20_sim": len(t),
            "top20_mean": statistics.fmean(t) if t else None,
            "n_universe": len(u),
            "universe_mean": statistics.fmean(u) if u else None,
        })
    claim = {
        "source_rows": {"minute_bars_unified": counter[0],
                        "market_data": daily_fetched,
                        "hist_screener_items": hist_items},
        "generated_rows": {"top20_sims": len(top_rets), "universe_sims": len(uni_rets)},
        "persisted_rows": {"json": 0},
    }
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "params": {"days": days, "signal_dates": sorted(hist), "trade_dates": eval_dates,
                   "min_tv": MIN_TV, "stop_pct": eb.STOP_PCT, "target_pct": eb.TARGET_PCT,
                   "cost": eb.COST, "time_exit": eb.TIME_EXIT_TM,
                   "screener": {"top_n": 20, "min_atr_pct": 4.75, "max_atr_pct": 10.3,
                                "regime_block": "off"}},
        "collection": {"hist_files_used": len(hist), "hist_files_missing": missing,
                       "top_pairs": len(top_keys), "top_no_bars": top_no_bars,
                       "top_no_sim": top_no_sim,
                       "top_bad_items": {d: hist[d]["n_bad"] for d in hist}},
        "top20": {"stats": top_stats},
        "universe": {"stats": uni_stats,
                     "minute_stock_days": counters["minute_stock_days"],
                     "eligible_stock_days": counters["eligible"],
                     "traded_stock_days": counters["traded_uni"]},
        "difference": {"diff": diff, "diff_t": diff_t, "ci_lo": ci_lo, "ci_hi": ci_hi},
        "verdict": judge_selection(diff, diff_t),
        "per_day": per_day_out,
        "claim": claim,
    }
    try:
        payload["claim"]["persisted_rows"] = {"json": write_json(OUT_JSON, payload)}
    except OSError as exc:
        print(f"[evaluate] 출력 실패: {exc}", file=sys.stderr)
        return None
    print_result(payload)
    print("[claim] " + json.dumps(claim, ensure_ascii=False, separators=(",", ":")),
          file=sys.stderr)
    return payload


def _pct_cell(v, nd=2):
    return "n/a" if v is None else f"{v * 100:+.{nd}f}"


def print_result(payload):
    p = payload["params"]
    top = payload["top20"]["stats"]
    uni = payload["universe"]["stats"]
    dif = payload["difference"]
    print(f"[meta] days={p['days']} signal={p['signal_dates'][0]}..{p['signal_dates'][-1]} "
          f"trade={p['trade_dates'][0]}..{p['trade_dates'][-1]} "
          f"min_tv={p['min_tv'] / 1e8:.0f}억 cost={p['cost'] * 100:.2f}% "
          f"stop={p['stop_pct'] * 100:.2f}% target={p['target_pct'] * 100:.1f}%")
    print(f"{'그룹':<10}{'n':>8}{'평균ret%':>10}{'sd':>8}{'t':>8}{'95%CI':>15}{'승률':>8}")
    for label, s in (("top20", top), ("universe", uni)):
        t_c = "n/a" if s["t"] is None else f"{s['t']:+.2f}"
        ci = "n/a" if s["t"] is None else f"[{s['ci_lo'] * 100:+.2f},{s['ci_hi'] * 100:+.2f}]"
        win = "n/a" if s["win_rate"] is None else f"{s['win_rate'] * 100:.1f}"
        print(f"{label:<10}{s['n']:>8,}{_pct_cell(s['mean']):>10}{_pct_cell(s['sd']):>8}"
              f"{t_c:>8}{ci:>15}{win:>8}")
    print()
    for row in payload["per_day"]:
        print(f"[day] {row['trade_date']} signal={row['signal_date']} "
              f"top20 n={row['n_top20_sim']} mean={_pct_cell(row['top20_mean'])} "
              f"universe n={row['n_universe']} mean={_pct_cell(row['universe_mean'])}")
    diff_c = "n/a" if dif["diff"] is None else f"{dif['diff'] * 100:+.2f}"
    t_c = "n/a" if dif["diff_t"] is None else f"{dif['diff_t']:+.2f}"
    print(f"판정: top20 - universe 차이 {diff_c}%p (t={t_c}) → {payload['verdict']}")


def write_json(path, payload):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".screener_selection_validation_", suffix=".tmp",
                               dir=d)
    os.chmod(tmp, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return 1


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="스크리너 선별 검증 — top20 vs 유니버스 과거 판정(DB 읽기 전용)")
    sub = ap.add_subparsers(dest="command", required=True)
    for name, help_ in (("collect", "과거 signal_date 별 스크리너 재실행 → hist JSON 보존"),
                        ("evaluate", "hist top20 vs 유니버스 D+1 시뮬 판정")):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--days", type=int, default=26, help="최근 N 거래일 (기본 26)")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.days < 1:
        print("[screener_selection] --days 는 1 이상이어야 한다", file=sys.stderr)
        return 2
    conn = eb.get_conn()
    try:
        result = collect(conn, args.days) if args.command == "collect" \
            else evaluate(conn, args.days)
    except psycopg2.Error as exc:
        print(f"[screener_selection] DB 오류: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0 if result is not None else 1


if __name__ == "__main__":
    sys.exit(main())
