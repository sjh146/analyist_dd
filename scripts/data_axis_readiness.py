#!/usr/bin/env python3
"""데이터 축 준비도 자동 판정 — needs_setup 데이터 항목의 '선행 조건'을 DB 실측으로 채점한다.

WHY (2026-10-10 엔지니어 자율, 헌장 §3 자율 범위 = 실험 등록):
    구동기 규칙 6 은 "pending 이 비면 상위 needs_setup 의 setup_needed 를 구현해 pending 으로
    승격하라"고 한다. 그런데 남은 세 데이터 항목(인트라데이 CG101/CG129 · 공매도 CG141 ·
    뉴스/SNS CG73/CG60)의 선행 조건은 **내가 만들 수 없는 수집 데이터**다 — 사람이 "이제
    됐나?" 를 매번 확인해야 한다. 그 확인을 기계화한다: DB 실측이 문턱을 넘으면 그 항목을
    pending 으로 자동 승격(자율)하고, 아니면 **막고 있는 정확한 숫자**를 보고한다.

    모델측 축은 19사이클 무개선으로 닫혔고(변환·HP·라벨·유니버스·앙상블·선별·가중·국면·
    창·정규화·보정), 남은 레버는 데이터 축 하나다(CG73). 즉 이 스크립트가 판정하는 문턱이
    곧 '다음 실험이 언제 가능한가'의 유일한 답이다.

읽기 전용. 운영 DB 스키마를 건드리지 않는다. host 에 psycopg2 가 없으므로
`docker exec stock_postgres psql` 로 질의하고, 패널 유니버스 코드는 컨테이너 python(numpy)로 읽는다.
`--promote` 는 준비된 축의 항목만 status=pending 으로 바꾼다(문턱 미달이면 아무것도 안 바꾼다).

사용:
    python3 scripts/data_axis_readiness.py                 # 표 출력
    python3 scripts/data_axis_readiness.py --json out.json # 증거 파일
    python3 scripts/data_axis_readiness.py --promote       # 준비된 항목만 pending 승격
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import date, timedelta

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKLOG = os.path.join(PROJ, "docs", "QUANT_MODEL_BACKLOG.json")
PANEL = "/app/app/models/wf/panel_prod200.npz"  # 폴백(구 기본값) — 아래 panel_path() 가 신선 패널을 우선한다
_PANEL_TEST_TOKENS = ("perm", "null", "synth")   # 널/순열/합성 패널은 측정 대상이 아니다
_PANEL_CACHE: str | None = None

# 문턱 — 백로그 항목의 setup_needed/note 에 적힌 '해소 조건'에서 그대로 옮긴 값.
TH = {
    "intraday_bars_per_day": 300,   # 전 구간(09:00~15:30) ≈ 391봉. 30봉(꼬리)이면 XR26 미수리.
    "intraday_min_dates": 20,       # '6일 표본 한계' 해소 하한
    "panel_cover_frac": 0.75,       # 패널 유니버스(200) 대비 75% = 150종목
    "short_min_days": 250,          # 279일 패널 폴드 전체를 덮으려면 ≥250거래일 이력
    "news_min_days": 400,           # 420일 패널 창을 덮으려면 ≥400일 이력
}

# 이미 실측으로 **종결된** 축 — '커버리지/이력 대기'로 오보하지 않도록 사유를 고정한다.
# (종결 = 그 축을 실제로 학습·검증해 판정까지 냈다는 뜻. 데이터가 더 쌓여도 재시험하지 않는다.)
CLOSED_AXES = {
    "short_selling": "축 종결(CG323, 2026-11-18 · 신선 패널 5폴드×5시드 첫 측정: 짝 Δ+0.0096 · "
                     "돈 k3 −0.61%p t−1.68/k5 −0.23 t−0.84 → 모델 레버 아님)",
    "news::sns_posts": "축 종결(CG327, 2026-11-18 · SNS 관심·모멘텀·게시량 9피처 패널 주입 후 "
                       "단일피처 스크린: 선별문턱 |AUC−0.5|≥0.044 통과 0/9, 최고 snsa_posts "
                       "0.4700(edge 0.030) · 행 채움 30%)",
}


def _psql(sql: str) -> list[list[str]]:
    """docker exec psql → 탭/파이프 구분 행. 실패는 예외로(조용히 0 을 반환하지 않는다)."""
    cmd = ["docker", "exec", "stock_postgres", "psql", "-U", "stock_user",
           "-d", "stock_trading", "-t", "-A", "-F", "|", "-c", sql]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError(f"psql 실패 rc={out.returncode}: {out.stderr.strip()[:300]}")
    rows = []
    for line in out.stdout.splitlines():
        line = line.rstrip()
        if not line:
            continue
        rows.append(line.split("|"))
    return rows


def panel_path() -> str:
    """측정 대상 패널 경로 — env DAR_PANEL > 최신 신선 패널(mtime) > 구 기본값.

    WHY (2026-11-18 CG326 실측): 커버리지를 **고정 패널**(panel_prod200, 구간 ~2026-09-23)
    유니버스로만 재고 있었다. 같은 원천을 신선 패널로 재면 short_selling 커버리지가
    0.115 → 0.880, news_events 0.13 → 0.54 로 달라진다 — 즉 '커버리지 부족' 보고의 상당 부분이
    측정 artifact 였다(수집이 늘어도 분모가 낡아 영원히 0.1 대로 보인다).
    """
    global _PANEL_CACHE
    if _PANEL_CACHE:
        return _PANEL_CACHE
    env = os.environ.get("DAR_PANEL")
    if env:
        _PANEL_CACHE = env
        return env
    code = (
        "import glob,os;"
        "ps=[p for p in glob.glob('/app/app/models/wf/panel_*.npz') "
        "if not any(t in os.path.basename(p) for t in "
        f"{list(_PANEL_TEST_TOKENS)!r})];"
        # 생산형(유동성/프로덕션) 패널을 우선 — 실험용 소형 패널이 분모를 흔들지 않게
        "pp=[p for p in ps if ('liq' in os.path.basename(p) or 'prod' in os.path.basename(p))];"
        "ps=pp or ps;"
        "ps.sort(key=lambda p: os.path.getmtime(p), reverse=True);"
        "print(ps[0] if ps else '')"
    )
    try:
        out = subprocess.run(["docker", "exec", "stock_xgboost_ml", "python", "-c", code],
                             capture_output=True, text=True, timeout=60)
        if out.returncode == 0 and out.stdout.strip():
            _PANEL_CACHE = out.stdout.strip()
            return _PANEL_CACHE
    except Exception:                                # noqa: BLE001 — 조회 실패는 폴백으로
        pass
    _PANEL_CACHE = PANEL
    return _PANEL_CACHE


def panel_codes() -> set[str]:
    """측정 패널(panel_path())의 종목 코드 집합 — 커버리지 분모."""
    code = (
        "import numpy as np;"
        f"z=np.load({panel_path()!r},allow_pickle=True);"
        "c=sorted(set(str(x) for x in z['codes']));"
        "print(','.join(c))"
    )
    out = subprocess.run(["docker", "exec", "stock_xgboost_ml", "python", "-c", code],
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(f"패널 코드 읽기 실패: {out.stderr.strip()[:300]}")
    return {c for c in out.stdout.strip().split(",") if c}


def _f(x, default=0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


# 인트라데이 원천은 **두 개**다 — 한 테이블만 채점하면 '이력 부족'과 '봉 부족'을 혼동한다.
#   minute_bars        : KIS 당일분봉 (실측 30봉/일 = 15:01~15:30 꼬리만, XR26 수리 전 적재분)
#   minute_close_bars  : Naver 분봉 종가 (실측 300~350봉/일 = 전 구간, 2026-11-10~ 적립 중)
# 실측(2026-11-23 19:2x): minute_bars 19일/30.0봉/300종목 vs minute_close_bars 9일/348봉/47~426종목.
# 즉 두 경로의 **막는 숫자가 다르다**(봉 vs 이력) — 하나로 채점하면 "레버 없음"을 잘못 보고한다.
INTRADAY_TABLES = ("minute_bars", "minute_close_bars")


def check_intraday() -> dict:
    """분봉 = '전 구간'이 적재됐는가(종목당 하루 봉수). 30봉 꼬리면 XR26 미수리."""
    rows = _psql(
        "WITH d AS (SELECT stock_code, trade_date, count(*) c FROM minute_bars GROUP BY 1,2) "
        "SELECT count(*), "
        "coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY c),0), "
        "count(DISTINCT trade_date) FROM d;"
    )
    pairs = int(_f(rows[0][0])) if rows else 0
    med_bars = _f(rows[0][1]) if rows else 0.0
    n_dates = int(_f(rows[0][2])) if rows else 0
    codes = {r[0] for r in _psql("SELECT DISTINCT stock_code FROM minute_bars;")} if pairs else set()
    return {"pairs": pairs, "median_bars_per_day": med_bars, "n_dates": n_dates,
            "n_codes": len(codes), "codes": codes}


def check_intraday_table(table: str) -> dict:
    """한 분봉 테이블의 적재 상태 — check_intraday() 의 일반화(+구간).

    봉 판정은 최신일(bars_last_date), 이력 판정은 전구간(봉>=문턱) 날짜수(n_full_dates)로 낸다.
    전 이력 중앙값은 수리 후에도 수리 전 날짜가 다수라 계속 '미수리'로 오탐한다(2026-11-24:
    minute_bars 최신일 391봉/종목 vs 전 이력 중앙값 30).
    """
    rows = _psql(
        f"WITH d AS (SELECT stock_code, trade_date, count(*) c FROM {table} GROUP BY 1,2) "
        "SELECT count(*), "
        "coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY c),0), "
        "count(DISTINCT trade_date), min(trade_date), max(trade_date) FROM d;"
    )
    r = rows[0] if rows else ["0", "0", "0", "", ""]
    pairs = int(_f(r[0]))
    codes = {x[0] for x in _psql(f"SELECT DISTINCT stock_code FROM {table};")} if pairs else set()
    th_bars = int(TH["intraday_bars_per_day"])
    extra = _psql(
        f"WITH d AS (SELECT stock_code, trade_date, count(*) c FROM {table} GROUP BY 1,2), "
        "per_date AS (SELECT trade_date, percentile_cont(0.5) WITHIN GROUP (ORDER BY c) bpc "
        "FROM d GROUP BY 1) "
        "SELECT coalesce((SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY bpc) FROM "
        "(SELECT bpc FROM per_date ORDER BY trade_date DESC LIMIT 5) x),0), "
        f"coalesce((SELECT count(*) FROM per_date WHERE bpc >= {th_bars}),0), "
        "coalesce((SELECT max(bpc) FROM per_date),0), "
        "coalesce((SELECT bpc FROM per_date ORDER BY trade_date DESC LIMIT 1),0);"
    )
    e = extra[0] if extra else ["0", "0", "0", "0"]
    bars_recent = _f(e[0])
    n_full_dates = int(_f(e[1]))
    return {"pairs": pairs, "median_bars_per_day": _f(r[1]), "n_dates": int(_f(r[2])),
            "bars_recent_5d": bars_recent, "n_full_dates": n_full_dates,
            "max_bars_per_day": _f(e[2]), "bars_last_date": _f(e[3]),
            "min_date": r[3] if len(r) > 3 else "", "max_date": r[4] if len(r) > 4 else "",
            "n_codes": len(codes), "codes": codes}


def project_reach_date(max_date: str, have: int, need: int) -> str:
    """(need-have) 거래일을 **평일 기준**으로 더한 예상 도달일. 공휴일 미반영 = 추정치."""
    if have >= need:
        return ""
    try:
        d = date.fromisoformat(str(max_date)[:10])
    except ValueError:
        return ""
    left = need - have
    while left > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            left -= 1
    return d.isoformat()


def check_short() -> dict:
    """공매도(krx_short_selling) 수집 범위·이력."""
    rows = _psql(
        "SELECT count(*), count(DISTINCT stock_code), count(DISTINCT trade_date), "
        "min(trade_date), max(trade_date) FROM krx_short_selling;"
    )
    r = rows[0] if rows else ["0", "0", "0", "", ""]
    codes = {x[0] for x in _psql("SELECT DISTINCT stock_code FROM krx_short_selling;")}
    # 누적 커버(codes 합집합)는 '과거에 한 번이라도 들어왔는가'만 본다 — 수집 범위가 줄면
    # 최근 일별 커버는 붕괴하는데 누적은 1.0 으로 남아 착시를 만든다(실측 2026-12-03:
    # 2026-11-18 부터 일 2,601→200행, 패널내 192→15종목인데 누적 커버 1.0).
    daily = {}
    for d, joined in _psql(
        "SELECT trade_date, string_agg(DISTINCT stock_code, ',') FROM krx_short_selling "
        "WHERE trade_date >= (SELECT max(trade_date) FROM krx_short_selling) - 21 "
        "GROUP BY trade_date ORDER BY trade_date;"
    ):
        daily[str(d)[:10]] = {c for c in (joined or "").split(",") if c}
    return {"n_rows": int(_f(r[0])), "n_codes": int(_f(r[1])), "n_days": int(_f(r[2])),
            "min_date": r[3], "max_date": r[4], "codes": codes, "daily_codes": daily}


def check_news(table: str) -> dict:
    """뉴스/SNS 이력·커버리지. 테이블별 컬럼 차이를 흡수한다."""
    if table == "news_events":
        date_col, code_col = "event_date", "stock_code"
    elif table == "sns_posts":
        date_col, code_col = "posted_at", "stock_code"
    else:
        date_col, code_col = "trade_date", "stock_code"
    try:
        rows = _psql(
            f"SELECT count(*), count(DISTINCT {code_col}), "
            f"count(DISTINCT {date_col}::date), min({date_col}::date), max({date_col}::date) "
            f"FROM {table};"
        )
    except RuntimeError as e:
        return {"error": str(e)[:200], "codes": set()}
    r = rows[0] if rows else ["0", "0", "0", "", ""]
    codes = {x[0] for x in _psql(f"SELECT DISTINCT {code_col} FROM {table};")} if _f(r[0]) else set()
    return {"n_rows": int(_f(r[0])), "n_codes": int(_f(r[1])), "n_days": int(_f(r[2])),
            "min_date": r[3], "max_date": r[4], "codes": codes}


def evaluate(pc: set[str]) -> list[dict]:
    """축별 준비 판정. 각 축은 (준비여부, 항목 id, 막는 숫자)를 남긴다."""
    denom = max(1, len(pc))
    out = []

    # 1) 인트라데이 (CG129/CG101/CG197) — 두 원천 테이블을 각각 채점(막는 숫자가 다르다)
    tracks = {}
    for tbl in INTRADAY_TABLES:
        tr = check_intraday_table(tbl)
        cov = len(tr["codes"] & pc) / denom
        t_ready = (tr["bars_last_date"] >= TH["intraday_bars_per_day"]
                   and tr["n_full_dates"] >= TH["intraday_min_dates"]
                   and cov >= TH["panel_cover_frac"])
        why = []
        if tr["bars_last_date"] < TH["intraday_bars_per_day"]:
            why.append(f"최신일 봉 {tr['bars_last_date']:.0f}<{TH['intraday_bars_per_day']}"
                       "(수집기 미수리)")
        if tr["n_full_dates"] < TH["intraday_min_dates"]:
            why.append(f"전구간 이력 {tr['n_full_dates']}<{TH['intraday_min_dates']}일")
        if cov < TH["panel_cover_frac"]:
            why.append(f"커버 {cov:.2f}<{TH['panel_cover_frac']}")
        tracks[tbl] = {
            "ready": t_ready, "pairs": tr["pairs"],
            "median_bars_per_day": round(tr["median_bars_per_day"], 1),
            "bars_last_date": round(tr["bars_last_date"], 1),
            "bars_recent_5d": round(tr["bars_recent_5d"], 1),
            "n_dates": tr["n_dates"], "n_full_dates": tr["n_full_dates"], "n_codes": tr["n_codes"],
            "span": f"{tr['min_date']}~{tr['max_date']}",
            "panel_cover_frac": round(cov, 3),
            "blocking": " · ".join(why),
            "eta_n_dates": project_reach_date(tr["max_date"], tr["n_full_dates"],
                                              TH["intraday_min_dates"]),
        }
    it = check_intraday()
    cover = tracks[INTRADAY_TABLES[0]]["panel_cover_frac"]
    ready = any(t["ready"] for t in tracks.values())
    out.append({
        "axis": "intraday", "items": ["CG129", "CG101", "CG197"], "ready": ready,
        "blocking": "" if ready else " · ".join(f"{t}: {r['blocking']}"
                                               for t, r in tracks.items() if r["blocking"]),
        "measured": {"pairs": it["pairs"], "median_bars_per_day": it["median_bars_per_day"],
                     "n_dates": it["n_dates"], "panel_cover_frac": round(cover, 3)},
        "tracks": tracks,
        "thresholds": {"median_bars_per_day": TH["intraday_bars_per_day"],
                       "n_dates": TH["intraday_min_dates"],
                       "panel_cover_frac": TH["panel_cover_frac"]},
    })

    # 2) 공매도 (CG141) — 수집 범위(패널 유니버스) + 이력
    sh = check_short()
    cover = len(sh["codes"] & pc) / denom
    ready = cover >= TH["panel_cover_frac"] and sh["n_days"] >= TH["short_min_days"]
    daily = sh.get("daily_codes") or {}
    last5 = sorted(daily)[-5:]
    recent_cov = min((len(daily[d] & pc) / denom) for d in last5) if last5 else 0.0
    recent_rows = [len(daily[d]) for d in last5]
    scope_broken = bool(last5) and recent_cov < TH["panel_cover_frac"]
    closed = CLOSED_AXES.get("short_selling")
    blocking = closed or ("수집 범위(수집기 소유)·이력 누적 필요" if not ready else "")
    if scope_broken:
        blocking = ("일별 수집 범위 붕괴 — 누적 커버 %.2f 는 착시(최근5일 min %.2f)"
                    % (cover, recent_cov)) + (f" · {closed}" if closed else "")
    out.append({
        "axis": "short_selling", "items": ["CG141"], "ready": ready and not closed,
        "closed": closed or "",
        "blocking": blocking,
        "measured": {"n_rows": sh["n_rows"], "n_codes": sh["n_codes"], "n_days": sh["n_days"],
                     "span": f"{sh['min_date']}~{sh['max_date']}",
                     "panel_cover_frac": round(cover, 3),
                     "panel_cover_recent5d_min": round(recent_cov, 3),
                     "rows_per_day_recent": recent_rows},
        "thresholds": {"panel_cover_frac": TH["panel_cover_frac"], "n_days": TH["short_min_days"]},
    })

    # 3) 뉴스/SNS (CG73/CG60) — 커버리지 + 이력
    best = None
    for tbl in ("news_events", "sns_posts"):
        d = check_news(tbl)
        if d.get("error"):
            out.append({"axis": f"news::{tbl}", "items": ["CG73"], "ready": False,
                        "blocking": f"질의 실패: {d['error']}", "measured": {}, "thresholds": {}})
            continue
        cover = len(d["codes"] & pc) / denom
        ready = cover >= TH["panel_cover_frac"] and d["n_days"] >= TH["news_min_days"]
        closed = CLOSED_AXES.get(f"news::{tbl}")
        rec = {"axis": f"news::{tbl}", "items": ["CG73", "CG60"], "ready": ready and not closed,
               "closed": closed or "",
               "blocking": (closed or ("커버리지(패널 유니버스)·이력(≥400d) 동시 필요" if not ready else "")),
               "measured": {"n_rows": d["n_rows"], "n_codes": d["n_codes"], "n_days": d["n_days"],
                            "span": f"{d['min_date']}~{d['max_date']}",
                            "panel_cover_frac": round(cover, 3)},
               "thresholds": {"panel_cover_frac": TH["panel_cover_frac"],
                              "n_days": TH["news_min_days"]}}
        out.append(rec)
        if best is None or (rec["ready"] and not best["ready"]):
            best = rec
    return out


def load_backlog() -> dict:
    with open(BACKLOG, encoding="utf-8") as f:
        return json.load(f)


def save_backlog(b: dict) -> None:
    tmp = BACKLOG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(b, f, ensure_ascii=False, indent=2)
    os.replace(tmp, BACKLOG)


def needs_fields_ok(item: dict) -> list[str]:
    """규칙: command·counterfactual·success 가 없으면 pending 승격 불가(판정 불가 실험)."""
    return [k for k in ("command", "counterfactual", "success") if not item.get(k)]


def promote(axes: list[dict], backlog: dict) -> list[tuple[str, str]]:
    """준비된 축의 항목만 pending 으로 승격. 미달이면 아무것도 바꾸지 않는다."""
    ready_ids = {iid for a in axes if a["ready"] for iid in a["items"]}
    if not ready_ids:
        return []
    changed = []
    for it in backlog.get("items", []):
        iid = it.get("id")
        if iid not in ready_ids or it.get("status") != "needs_setup":
            continue
        missing = needs_fields_ok(it)
        if missing:
            changed.append((iid, f"보류(missing {','.join(missing)})"))
            continue
        it["status"] = "pending"
        changed.append((iid, "pending"))
    return changed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", dest="json_out", default=None)
    ap.add_argument("--promote", action="store_true")
    a = ap.parse_args()

    pc = panel_codes()
    axes = evaluate(pc)
    print(f"데이터 축 준비도 (패널 유니버스 {len(pc)}종목 · {os.path.basename(panel_path())})")
    for ax in axes:
        flag = "CLOSED" if ax.get("closed") else ("READY" if ax["ready"] else "BLOCKED")
        m = ax["measured"]
        detail = " · ".join(f"{k}={v}" for k, v in m.items() if k != "codes")
        print(f"  [{flag:7}] {ax['axis']:18} {detail}")
        for tbl, tr in (ax.get("tracks") or {}).items():
            eta = f" · 20일 도달 추정 {tr['eta_n_dates']}" if tr.get("eta_n_dates") else ""
            print(f"            · {tbl:18} 최신일봉={tr.get('bars_last_date')} "
                  f"전구간일={tr.get('n_full_dates')}/{tr['n_dates']}일 "
                  f"커버={tr['panel_cover_frac']} ({tr['span']})"
                  f"{'  READY' if tr['ready'] else '  — ' + tr['blocking']}{eta}")
        if not ax["ready"] and ax["blocking"]:
            print(f"            ↳ {ax['blocking']}")

    if a.json_out:
        cp = json.loads(json.dumps(axes))
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump({"panel_universe": len(pc), "axes": cp}, f, ensure_ascii=False, indent=2)
        print(f"증거: {a.json_out}")

    if a.promote:
        b = load_backlog()
        changed = promote(axes, b)
        if changed:
            save_backlog(b)
            for iid, st in changed:
                print(f"승격: {iid} → {st}")
        else:
            print("승격 없음 — 준비된 축 없음(문턱 미달).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
