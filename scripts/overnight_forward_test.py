#!/usr/bin/env python3
"""오버나이트 모멘텀(R004) 포워드 테스트 원장 — 종가 매수 → 다음날 시가 매도를 실측 기록한다.

WHY(ASK010): docs/OVERNIGHT_MOMENTUM_R004.md 의 20세션 판정은 **체결가 기록** 없이는 불가능하다.
백테스트는 "종가에 사고 시가에 판다"를 가정했으므로, 실전에서 그 두 가격에 실제로 체결되는지가
판정의 핵심이다. 실주문 슬리브(트레이더 경로)는 사용자 승인·장 마감 후 작업이므로, 그 전에
**일봉 확정가 기준 포워드 원장**을 매일 적재해 신호가 살아있는지를 먼저 측정한다.

규칙 고정(결과를 보기 전에 정하고 리포트에 함께 남긴다 — 사후 선택 편향 차단):
  유니버스: 보통주(ETF/ETN 제외) · 종가 1,000원 이상 · 거래대금 50억 이상 · 전일대비 +3.45%~+8%
  선별   : 1종목 슬리브 = 5만원으로 1주라도 살 수 있는(종가<=50,000원) 적격 후보 중 **등락률 최소**
           (동률이면 거래대금 큰 쪽, 그다음 종목코드 오름차순).
           이 규칙은 결과를 보기 전에 910일로 검증해 골랐다(overnight_pool_audit 계열 실측):
             등락률 최소 +0.206%/t=+2.53 (4/4년 양수) · 거래대금 최대 **-0.630%/t=-2.42** (3/4년 음수)
             · 등락률 최대 -0.450%/t=-1.92
           밴드 안에서 등락률이 낮을수록 좋고 높을수록 나빴다(5분위 +0.167% → -0.326% 단조).
           "거래대금 최대"를 그대로 썼다면 그 자체가 -0.6%/거래의 역선택이었다(리플레이 25세션 -1.50%로 재현).
           과최적화 위험은 남는다 — 그래서 20세션 포워드 창이 이 규칙의 진짜 검정이다.

  규모   : 5만원(수량=floor(50000/종가))
  청산   : D+1 시가(일봉 open_price)
  비용   : 스펙 0.18%(수수료 0.015%×2 + 거래세 0.15%) · 보수 0.21%(analyist_dd 실체결 검증값)

ASK011(12-02) 반영 — 요청을 그대로 넣지 않고 결합 재측정(scripts/r004_sleeve_audit.py)으로 판정:
  ① 등락률 상한 +25%→+8%  : **반영**. 단 909일 재측정에서 슬리브 픽은 0건 바뀌었다(연율 54.3% 동일)
     — 선별이 '등락률 최소'라 상한은 구조적으로 안 걸린다. 실제 효과는 population(모집단) 판정
     기준이 우위 구간(3.45~8%)으로 좁혀지는 것이라, 그 목적에 맞게 근거를 남기고 반영했다.
  ② 거래대금 100~300억 우선: **기각**. 선별 1순위 키로 넣으면 연율 54.3%→11.2% · MaxDD -39.5%→-55.0%
     · 건당 +0.203%→+0.064%(t=0.93). 원인은 리포트 tv 구간 우위(+0.179%)가 등락률 교란이라는 것 —
     최소등락률 픽만 모으면 909일 전부 3.45~5% 구간이고, 그 안에서 100~300억(+0.150%/n=330)이
     그 외(+0.233%/n=579)보다 오히려 나쁘다.
  ③ breadth(상승종목비율) : **필터 미적용, 기록만**. K=1 에 게이트를 걸면 건당 +0.203%→+0.181%,
     K=3 에서만 +0.226%→+0.245%(DD -19.1%→-10.0%). 종목 수 확대와 함께 판단할 축이라 원장에 적재만 한다.
  ④ K=1→3 확대            : **승인 대기**. 자본 배분(5만→15만원) 결정이라 임의 확대하지 않고, 같은 규칙의
     상위 3종목을 shadow_k3 로 매 세션 정산해 승인 판단 근거를 쌓는다(주문 경로 무변경).

왜 ETF/ETN 을 빼는가: 리플레이에서 2X 레버리지 인버스 ETF(SOL SK하이닉스선물인버스2X)가 선별돼
하루 -18%가 났다. ETF 는 거래세가 없어 0.18% 비용 모델이 틀리고 레버리지 상품은 오버나이트
동역학이 주식과 다르다. 910일 재측정에서 보통주·5만원이하 부분표본은 n=67,118 평균 +0.1055%
t=+6.25 로 엣지가 그대로 남았다(scripts/overnight_pool_audit.py).

한계(정직하게): 일봉 확정가는 **동시호가 체결가를 가정**한 값이다. 실제 슬리피지(②판정)는
실주문 없이는 측정할 수 없으므로 원장에 fill_buy/fill_sell 이 비어 있고 리포트는 ②를 "미측정"으로
남긴다. 실주문 슬리브가 붙으면 같은 원장에 체결가만 채워 넣어 ②가 자동 계산된다.
단일 종목 슬리브의 표준편차는 하루 3%대라 20세션 평균의 표준오차가 0.7%p 수준이다 — 즉 슬리브
20건만으로는 +0.05% 와 0 을 구분할 수 없다. 그래서 원장은 **모집단(그날 적격 후보 전부)의 다음날
시가 수익률**도 함께 정산한다(세션당 수십~수백 건, 이쪽이 통계적 판정의 본체).

멱등: 원장은 trade_date 키 1행. 재실행은 이미 정산된 날짜를 건너뛰므로 크론 재시도에 안전하다.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

import psycopg2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from entry_rule_backtest import get_conn

KST = timezone(timedelta(hours=9))
REPORT_DIR = "/home/jhshi/analyist_dd/data/reports/overnight_forward_test"
LEDGER_PATH = os.path.join(REPORT_DIR, "ledger.jsonl")
REPORT_JSON = "/home/jhshi/analyist_dd/data/reports/overnight_forward_test.json"
REPORT_MD = "/home/jhshi/analyist_dd/data/reports/overnight_forward_test.md"

MIN_CLOSE = 1000.0
MIN_TV = 5_000_000_000.0
CHG_LOW = 0.0345
CHG_HIGH = 0.08
SHADOW_K = 3
BREADTH_LIMIT_CHG = 0.25
BUDGET_KRW = 50_000
TARGET_SESSIONS = 20
COST_SPEC = 0.0018
COST_CONSERVATIVE = 0.0021
AVG_THRESHOLD = 0.0005
SLIP_THRESHOLD = 0.001
FATAL_LOSS = -0.05
LOOKBACK_DAYS = 15
CATCHUP_DAYS = 7
WINDOW_START_FILE = os.path.join(REPORT_DIR, "window_start.txt")
STOCK_TYPES = ("STOCK", "UNKNOWN")

EXCLUDE_LABEL = {
    "not_stock": "ETF/ETN",
    "close_lt_min": "종가<1,000",
    "tv_lt_min": "거래대금<50억",
    "prev_close_missing": "전일종가없음",
    "chg_below": "등락률<+3.45%",
    "chg_above": "등락률>=+8%(상한)",
    "price_gt_budget": "5만원 초과(1주 불가)",
}


def load_bars(conn, start: date, end: date) -> dict[date, list[dict]]:
    """기간 내 일봉을 날짜별로 모은다(종가/시가/거래대금 결측 행은 제외)."""
    cur = conn.cursor()
    cur.execute(
        "select m.stock_code, m.trade_date, m.open_price, m.close_price, m.trading_value, "
        "       coalesce(s.instrument_type, 'UNKNOWN') "
        "from market_data m left join stocks s on s.stock_code = m.stock_code "
        "where m.trade_date between %s and %s "
        "  and m.open_price is not null and m.close_price is not null and m.trading_value is not null",
        (start, end),
    )
    rows = cur.fetchall()
    cur.close()
    by_date: dict[date, list[dict]] = {}
    for code, trade_date, open_px, close_px, tv, itype in rows:
        by_date.setdefault(trade_date, []).append(
            {
                "code": str(code),
                "open": float(open_px),
                "close": float(close_px),
                "tv": float(tv),
                "itype": str(itype),
            }
        )
    return by_date


def prev_close_map(by_date: dict[date, list[dict]], target: date) -> dict[str, float]:
    """직전 거래일 종가 사전(없으면 빈 사전)."""
    earlier = sorted(d for d in by_date if d < target)
    if not earlier:
        return {}
    return {row["code"]: row["close"] for row in by_date[earlier[-1]]}


def select_candidates(rows: list[dict], prev_close: dict[str, float]) -> tuple[list[dict], dict[str, int]]:
    """R004 유니버스 필터 — 적격 후보와 탈락 사유별 건수를 돌려준다."""
    eligible: list[dict] = []
    excluded = dict.fromkeys(EXCLUDE_LABEL, 0)
    for row in rows:
        if row["itype"] not in STOCK_TYPES:
            excluded["not_stock"] += 1
            continue
        if row["close"] < MIN_CLOSE:
            excluded["close_lt_min"] += 1
            continue
        if row["tv"] < MIN_TV:
            excluded["tv_lt_min"] += 1
            continue
        base = prev_close.get(row["code"])
        if not base or base <= 0:
            excluded["prev_close_missing"] += 1
            continue
        chg = row["close"] / base - 1.0
        if chg >= CHG_HIGH:
            excluded["chg_above"] += 1
            continue
        if chg < CHG_LOW:
            excluded["chg_below"] += 1
            continue
        if row["close"] > BUDGET_KRW:
            excluded["price_gt_budget"] += 1
            continue
        eligible.append({"code": row["code"], "close": row["close"], "tv": row["tv"], "chg": chg})
    return eligible, excluded


def pick_sleeve(eligible: list[dict]) -> dict | None:
    """1종목 슬리브 선정 — 등락률 최소(동률이면 거래대금 큰 쪽, 그다음 종목코드)."""
    ranked = rank_candidates(eligible)
    return ranked[0] if ranked else None


def rank_candidates(eligible: list[dict]) -> list[dict]:
    """선별 순위 — 등락률 오름차순, 동률이면 거래대금 큰 쪽, 그다음 종목코드.

    ASK011 ② '거래대금 100~300억 우선'은 **채택하지 않았다(실측 기각)**:
      같은 909일·같은 비용으로 100~300억을 선별 1순위 키로 넣으면 연율 54.3%→11.2%,
      MaxDD -39.5%→-55.0%, 건당 +0.203%→+0.064%(t=0.93)로 붕괴한다.
      원인: 선별이 '등락률 최소'라 909일 픽 전부가 3.45~5% 구간에서 나오는데, 그 구간 안에서
      최소등락률 픽을 거래대금으로 분해하면 100~300억(+0.150%/n=330)이 오히려
      그 외(+0.233%/n=579)보다 **나쁘다**. 리포트의 tv 구간 우위(+0.179%)는 등락률 분포가
      섞인 교란(confounding)이라 선별 우선순위로 옮기면 엣지가 깨진다.
      근거: scripts/r004_sleeve_audit.py → data/reports/r004_sleeve_audit_latest.json
    """
    return sorted(eligible, key=lambda r: (r["chg"], -r["tv"], r["code"]))


def session_breadth(rows: list[dict], prev_close: dict[str, float]) -> dict:
    """D일 breadth(상승종목비율) — 유니버스(종가>=1,000·거래대금>=50억·전일종가·상하한 제외) 중 chg>0 비율.

    분모의 상하한 제외는 **±25%** 다(후보 상한 +8% 가 아니다). 3분위 컷(T1<46.6%·T3>59.9%)이
    ±25% 기준으로 계산돼 있으므로, 후보 상한을 그대로 쓰면 급락주가 분모에서 빠져 breadth 가
    위로 치우치고 T1/T2/T3 와 비교 불가능해진다(리포트 3분위 주석과 같은 정의를 유지).
    다음날 시가 존재 여부는 기록 시점에 알 수 없어 분모에서 제외한다(리포트 기준과의 유일한 차이).
    """
    adv = tot = 0
    for row in rows:
        base = prev_close.get(row["code"])
        if not base or base <= 0 or row["close"] < MIN_CLOSE or row["tv"] < MIN_TV:
            continue
        chg = row["close"] / base - 1.0
        if chg >= BREADTH_LIMIT_CHG or chg <= -BREADTH_LIMIT_CHG:
            continue
        tot += 1
        if chg > 0:
            adv += 1
    return {"adv": adv, "tot": tot, "ratio": (adv / tot) if tot else None}


def size_position(price: float, budget: float = BUDGET_KRW) -> tuple[int, float]:
    """예산 내 정수 수량과 실제 투입금액(1주도 못 사면 0, 0.0)."""
    if price <= 0:
        return 0, 0.0
    qty = int(budget // price)
    return qty, round(qty * price, 2)


def net_return(entry_px: float, exit_px: float, cost: float) -> float:
    """매수→매도 순수익률에 왕복 비용을 반영한 net 수익률."""
    if entry_px <= 0:
        raise ValueError("entry_px must be positive")
    return exit_px * (1.0 - cost) / entry_px - 1.0


def build_session_row(trade_date: date, rows: list[dict], prev_close: dict[str, float]) -> dict:
    """세션 1건의 원장 행 — 후보·선별·탈락사유를 그대로 남긴다.

    shadow_k3: ASK011 ④(K=1→3) 판단용 그림자 기록. 주문이 아니라 같은 규칙의 상위 3종목을
    다음날 시가로 정산해 두는 것 — 승인 전에 K=3 이 실제로 분산 효과를 내는지 포워드로 검증한다.
    """
    eligible, excluded = select_candidates(rows, prev_close)
    ranked = rank_candidates(eligible)
    pick = ranked[0] if ranked else None
    row = {
        "trade_date": trade_date.isoformat(),
        "status": "no_candidate" if pick is None else "pending",
        "eligible_count": len(eligible),
        "breadth": session_breadth(rows, prev_close),
        "excluded": excluded,
        "candidates": [
            {"code": c["code"], "close": c["close"], "tv": c["tv"], "chg": round(c["chg"], 6)}
            for c in ranked
        ],
        "shadow_k3": [
            {
                "code": c["code"],
                "close": c["close"],
                "chg": round(c["chg"], 6),
                "qty": size_position(c["close"])[0],
            }
            for c in ranked[:SHADOW_K]
        ],
        "pick": None,
        "fill_buy": None,
        "fill_sell": None,
        "sell_slippage": None,
    }
    if pick is not None:
        qty, notional = size_position(pick["close"])
        row["pick"] = {
            "code": pick["code"],
            "close": pick["close"],
            "chg": round(pick["chg"], 6),
            "qty": qty,
            "notional": notional,
        }
        if qty == 0:
            row["status"] = "skipped_too_expensive"
    return row


def population_stats(candidates: list[dict], settle_rows: list[dict], cost: float = COST_SPEC) -> dict:
    """그날 적격 후보 전체의 다음날 시가 net 수익률 분포(모집단 판정용)."""
    opens = {r["code"]: r["open"] for r in settle_rows}
    returns = [
        net_return(cand["close"], opens[cand["code"]], cost)
        for cand in candidates
        if opens.get(cand["code"])
    ]
    n = len(returns)
    if n == 0:
        return {"n": 0, "avg": None, "sd": None, "t": None, "win_rate": None}
    avg = statistics.fmean(returns)
    sd = statistics.pstdev(returns) if n > 1 else 0.0
    t = avg / (sd / math.sqrt(n)) if sd > 0 else None
    return {
        "n": n,
        "avg": avg,
        "sd": sd,
        "t": t,
        "win_rate": sum(1 for v in returns if v > 0) / n,
    }


def settle_row(
    row: dict,
    settle_date: date,
    next_open: float | None,
    pop: dict | None,
    opens: dict[str, float] | None = None,
) -> dict:
    """다음 거래일 시가로 정산한다(시가 없으면 대기 유지).

    opens: 종목코드 → 다음날 시가 사전. 주면 shadow_k3(상위 3종목)도 함께 정산한다.
    """
    out = dict(row)
    out["population"] = pop
    if not out.get("pick") or next_open is None:
        return out
    entry = float(out["pick"]["close"])
    out["settle_date"] = settle_date.isoformat()
    out["settle_price"] = float(next_open)
    out["gross_ret"] = next_open / entry - 1.0
    out["net_ret"] = net_return(entry, next_open, COST_SPEC)
    out["net_ret_cons"] = net_return(entry, next_open, COST_CONSERVATIVE)
    out["pnl_krw"] = round(out["net_ret"] * float(out["pick"]["notional"]), 0)
    out["buy_slippage"] = None
    out["sell_slippage"] = None
    if out.get("fill_buy") is not None:
        out["buy_slippage"] = float(out["fill_buy"]) / entry - 1.0
    if out.get("fill_sell") is not None:
        out["sell_slippage"] = float(out["fill_sell"]) / float(next_open) - 1.0
    out["status"] = "settled"
    if opens:
        settled = []
        for item in out.get("shadow_k3") or []:
            exit_px = opens.get(item["code"])
            if not exit_px:
                continue
            settled.append(
                {
                    "code": item["code"],
                    "net_ret": net_return(float(item["close"]), float(exit_px), COST_SPEC),
                }
            )
        out["k3_settled"] = settled
        out["k3_net_ret"] = (
            statistics.fmean(s["net_ret"] for s in settled) if settled else None
        )
    return out


def summarize(rows: list[dict], target: int = TARGET_SESSIONS) -> dict:
    """판정 — ①슬리브 평균 / ②슬리피지 / ③치명손실 + 모집단 평균(t). ②는 실체결 없으면 None."""
    settled = [r for r in rows if r.get("status") == "settled"]
    nets = [float(r["net_ret"]) for r in settled]
    cons = [float(r["net_ret_cons"]) for r in settled]
    slips = [float(r["sell_slippage"]) for r in settled if r.get("sell_slippage") is not None]
    fatal = [r for r in settled if float(r["net_ret"]) < FATAL_LOSS]
    n = len(settled)
    avg = statistics.fmean(nets) if n else None
    sd = statistics.pstdev(nets) if n > 1 else 0.0
    slip_avg = statistics.fmean(slips) if slips else None
    c1 = None if avg is None else avg >= AVG_THRESHOLD
    c2 = None if slip_avg is None else slip_avg <= SLIP_THRESHOLD
    c3 = len(fatal) == 0
    if n < target:
        verdict = f"진행중 {n}/{target} 세션"
    elif c1 and c2 and c3:
        verdict = "확대 검토(①②③ 충족)"
    elif c1 and c2 is None and c3:
        verdict = "①③ 충족 · ② 미측정 — 실주문 체결가 필요"
    else:
        verdict = "기각/보류 — 미달 조건 있음"
    pops = [r["population"] for r in settled if r.get("population") and p_n(r["population"].get("n")) > 0]
    pop_n = sum(p_n(p["n"]) for p in pops)
    pop_avg = sum(float(p["avg"]) * p_n(p["n"]) for p in pops) / pop_n if pop_n else None
    var_parts = [(p_n(p["n"]) - 1, float(p["sd"])) for p in pops if p.get("sd") is not None and p_n(p["n"]) > 1]
    dof = sum(count for count, _ in var_parts)
    pop_var = sum(count * sd_i * sd_i for count, sd_i in var_parts) / dof if dof else 0.0
    pop_t = (
        pop_avg / math.sqrt(pop_var / pop_n) if pop_avg is not None and pop_var > 0 and pop_n > 1 else None
    )
    k3_rets = [float(r["k3_net_ret"]) for r in settled if r.get("k3_net_ret") is not None]
    k3_eq = 1.0
    for value in k3_rets:
        k3_eq *= 1.0 + value
    k3 = {
        "sessions": len(k3_rets),
        "avg_net_ret": statistics.fmean(k3_rets) if k3_rets else None,
        "win_rate": (sum(1 for v in k3_rets if v > 0) / len(k3_rets)) if k3_rets else None,
        "cum_return": (k3_eq - 1.0) if k3_rets else None,
    }
    return {
        "sessions_settled": n,
        "target_sessions": target,
        "avg_net_ret": avg,
        "net_ret_sd": sd,
        "net_ret_se": (sd / math.sqrt(n)) if n > 1 else None,
        "avg_net_ret_cons": statistics.fmean(cons) if n else None,
        "avg_gross_ret": statistics.fmean(float(r["gross_ret"]) for r in settled) if n else None,
        "win_rate": (sum(1 for v in nets if v > 0) / n) if n else None,
        "pnl_krw_total": round(sum(float(r.get("pnl_krw") or 0.0) for r in settled), 0),
        "fatal_losses": len(fatal),
        "slippage_measured": len(slips),
        "avg_sell_slippage": slip_avg,
        "population": {"trades": pop_n, "avg_net_ret": pop_avg, "t": pop_t},
        "shadow_k3": k3,
        "criteria": {"c1_avg": c1, "c2_slippage": c2, "c3_no_fatal": c3},
        "verdict": verdict,
    }


def read_ledger(path: str) -> dict[str, dict]:
    """원장을 trade_date 키로 읽는다(깨진 줄은 stderr 로 알리고 건너뛴다)."""
    out: dict[str, dict] = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            text = line.strip()
            if not text:
                continue
            try:
                row = json.loads(text)
            except json.JSONDecodeError as exc:
                print(f"[forward] 원장 {lineno}행 파싱 실패: {exc}", file=sys.stderr)
                continue
            out[str(row.get("trade_date"))] = row
    return out


def _atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_ledger(path: str, rows: dict[str, dict]) -> None:
    """원장 전체를 원자적으로 다시 쓴다(날짜 오름차순 JSONL)."""
    _atomic_write(path, "".join(json.dumps(rows[k], ensure_ascii=False) + "\n" for k in sorted(rows)))


def p_n(value) -> int:
    """모집단 건수를 안전하게 정수로(구 원장 행은 n 이 없을 수 있다)."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:+.3f}%"


def write_report(summary: dict, rows: dict[str, dict], json_path: str, md_path: str) -> None:
    """리포트(JSON+MD)를 원자적으로 쓴다."""
    payload = {
        "generated_at": datetime.now(KST).isoformat(timespec="seconds"),
        "spec": "docs/OVERNIGHT_MOMENTUM_R004.md",
        "rules": {
            "stock_types": list(STOCK_TYPES),
            "min_close": MIN_CLOSE,
            "min_trading_value": MIN_TV,
            "chg_range": [CHG_LOW, CHG_HIGH],
            "budget_krw": BUDGET_KRW,
            "pick_rule": "min_chg (동률: 거래대금 큰 쪽, 종목코드 오름차순)",
            "chg_cap_note": "ASK011: 상한 +8% — 슬리브 픽 변화 0건(909일), 모집단 기준만 조임",
            "tv_priority": "미적용 — 100~300억 우선은 909일 실측에서 연율 54.3%→11.2%로 기각",
            "breadth_gate": "미적용 — 기록만(ASK011 ③). 근거 reports/r004_sleeve_audit_latest.json",
            "shadow_k": SHADOW_K,
            "cost_spec": COST_SPEC,
            "cost_conservative": COST_CONSERVATIVE,
        },
        "summary": summary,
        "sessions": [rows[k] for k in sorted(rows)],
    }
    lines = [
        "# 오버나이트 모멘텀(R004) 포워드 테스트",
        "",
        f"생성 {payload['generated_at']} · 규칙 docs/OVERNIGHT_MOMENTUM_R004.md",
        "",
        "## 판정",
        "",
        f"- 세션 {summary['sessions_settled']}/{summary['target_sessions']} → **{summary['verdict']}**",
        "- 슬리브 평균 net {} (보수 0.21% 적용 {}) · gross {} · 승률 {} · SE {}".format(
            _pct(summary["avg_net_ret"]), _pct(summary["avg_net_ret_cons"]),
            _pct(summary["avg_gross_ret"]),
            "-" if summary["win_rate"] is None else f"{summary['win_rate'] * 100:.1f}%",
            _pct(summary["net_ret_se"]),
        ),
        f"- 누적 손익 {summary['pnl_krw_total']:.0f}원 · 치명손실 {summary['fatal_losses']}건",
        "- 슬리피지 측정 {}건{}".format(
            summary["slippage_measured"],
            f" 평균 {_pct(summary['avg_sell_slippage'])}" if summary["avg_sell_slippage"] is not None else " (실주문 없음 → 미측정)",
        ),
        "- 모집단(적격 후보 전체) {}건 평균 net {} (t={})".format(
            summary["population"]["trades"], _pct(summary["population"]["avg_net_ret"]),
            "-" if summary["population"]["t"] is None else f"{summary['population']['t']:+.2f}",
        ),
        "- 그림자 K=3(주문 없음·승인 대기) {}세션 평균 net {} · 승률 {} · 누적 {}".format(
            summary["shadow_k3"]["sessions"], _pct(summary["shadow_k3"]["avg_net_ret"]),
            "-" if summary["shadow_k3"]["win_rate"] is None else f"{summary['shadow_k3']['win_rate'] * 100:.1f}%",
            _pct(summary["shadow_k3"]["cum_return"]),
        ),
        "",
        "## 세션 원장",
        "",
        "| 세션 | 날짜 | 종목 | 종가 | 다음시가 | gross | net(0.18%) | net(0.21%) | K=3 net | breadth | 모집단 n | 모집단 net |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    index = 0
    for key in sorted(rows):
        row = rows[key]
        pick = row.get("pick") or {}
        pop = row.get("population") or {}
        breadth = (row.get("breadth") or {}).get("ratio")
        if row.get("status") == "settled":
            index += 1
            lines.append(
                "| {} | {} | {} | {:,.0f} | {:,.0f} | {} | {} | {} | {} | {} | {} | {} |".format(
                    index, key, pick.get("code", "-"), pick.get("close", 0.0), row.get("settle_price", 0.0),
                    _pct(row.get("gross_ret")), _pct(row.get("net_ret")), _pct(row.get("net_ret_cons")),
                    _pct(row.get("k3_net_ret")),
                    "-" if breadth is None else f"{breadth * 100:.0f}%",
                    pop.get("n", 0), _pct(pop.get("avg")),
                )
            )
        else:
            lines.append(
                "| - | {} | {} | {:,.0f} | - | - | - | - | - | {} | - | {} |".format(
                    key, pick.get("code", "-"), pick.get("close", 0.0),
                    "-" if breadth is None else f"{breadth * 100:.0f}%", row.get("status"),
                )
            )
    _atomic_write(json_path, json.dumps(payload, ensure_ascii=False, indent=2))
    _atomic_write(md_path, "\n".join(lines) + "\n")


def window_start() -> date | None:
    """포워드 창 시작일(고정 파일). 없으면 None — 창 시작 이전 날짜를 소급 기록하지 않는다."""
    if not os.path.exists(WINDOW_START_FILE):
        return None
    with open(WINDOW_START_FILE, encoding="utf-8") as fh:
        text = fh.read().strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        print(f"[forward] 창 시작일 파싱 실패: {text!r}", file=sys.stderr)
        return None


def default_start(end: date, ledger_path: str) -> date:
    """원장 마지막 다음날, 없으면 end-7일. 창 시작일보다 앞서지 않는다(일봉 적재 지연 catch-up)."""
    existing = sorted(read_ledger(ledger_path))
    base = date.fromisoformat(existing[-1]) + timedelta(days=1) if existing else end - timedelta(days=CATCHUP_DAYS)
    start = window_start()
    if start and base < start:
        return start
    return base


def _next_trading_date(all_dates: list[date], current: date) -> date | None:
    for candidate in all_dates:
        if candidate > current:
            return candidate
    return None


def run_once(conn, start: date, end: date, ledger_path: str, dry_run: bool) -> dict[str, dict]:
    """기간 내 미기록 날짜를 기록하고, 대기 행을 다음날 시가로 정산한다."""
    by_date = load_bars(conn, start - timedelta(days=LOOKBACK_DAYS), end)
    all_dates = sorted(by_date)
    ledger = read_ledger(ledger_path)
    for trade_date in all_dates:
        if not start <= trade_date <= end:
            continue
        key = trade_date.isoformat()
        existing = ledger.get(key)
        if existing and existing.get("status") == "settled":
            continue
        built = build_session_row(trade_date, by_date[trade_date], prev_close_map(by_date, trade_date))
        if existing:
            built["fill_buy"] = existing.get("fill_buy")
            built["fill_sell"] = existing.get("fill_sell")
        ledger[key] = built
    for key in sorted(ledger):
        row = ledger[key]
        if row.get("status") not in ("pending", "settled") or not row.get("pick"):
            continue
        settle_date = _next_trading_date(all_dates, date.fromisoformat(key))
        if settle_date is None:
            continue
        code = row["pick"]["code"]
        day_rows = by_date.get(settle_date, [])
        opens = {r["code"]: r["open"] for r in day_rows}
        next_open = opens.get(code)
        pop = population_stats(row.get("candidates") or [], day_rows)
        ledger[key] = settle_row(row, settle_date, next_open, pop, opens)
    if not dry_run:
        write_ledger(ledger_path, ledger)
    return ledger


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="R004 오버나이트 포워드 테스트 원장")
    parser.add_argument("--start", help="기록 시작일 YYYY-MM-DD (기본: 원장 마지막+1 또는 오늘)")
    parser.add_argument("--end", help="기록 종료일 YYYY-MM-DD (기본: 오늘 KST)")
    parser.add_argument("--ledger", default=LEDGER_PATH, help="원장 경로")
    parser.add_argument("--report-json", default=REPORT_JSON, help="리포트 JSON 경로")
    parser.add_argument("--report-md", default=REPORT_MD, help="리포트 MD 경로")
    parser.add_argument("--dry-run", action="store_true", help="쓰기 없이 결과만 출력")
    args = parser.parse_args(argv)

    end = date.fromisoformat(args.end) if args.end else datetime.now(KST).date()
    start = date.fromisoformat(args.start) if args.start else default_start(end, args.ledger)

    conn = get_conn()
    try:
        ledger = run_once(conn, start, end, args.ledger, args.dry_run)
    except psycopg2.Error as exc:
        print(f"[forward] DB 오류: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()

    summary = summarize(list(ledger.values()))
    if not args.dry_run:
        write_report(summary, ledger, args.report_json, args.report_md)
    print(f"[forward] 구간 {start}~{end} · 원장 {len(ledger)}행", file=sys.stderr)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
