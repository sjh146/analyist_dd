"""파이프라인 건강 점검 — 수집 → 정제 → 학습 → 추론 → 트레이딩 단계별 신선도·정합성.

읽기 전용. 문제가 있으면 '주의/실패'로 표시하고 종료코드 1을 준다.
사용: python3 scripts/pipeline_health.py [--json]
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import date, datetime, timezone

import psycopg2

ENV = "/home/jhshi/analyist_dd/.env"
FEED = "http://127.0.0.1:8090/screener_latest.json"


def load_env() -> None:
    if not os.path.exists(ENV):
        return
    with open(ENV, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def db():
    return psycopg2.connect(
        host="127.0.0.1", port=5434,
        dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
        user=os.environ.get("POSTGRES_USER", "stock_user"),
        password=os.environ.get("POSTGRES_PASSWORD", ""),
    )


def age_days(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        value = value.date()
    if not isinstance(value, date):
        return None
    return (date.today() - value).days


def check_collect(cur) -> list[dict]:
    rows = []
    cur.execute("select max(trade_date), count(*) from market_data")
    latest, count = cur.fetchone()
    rows.append({"stage": "수집", "item": "일봉(market_data)", "value": f"{latest} · {count:,}행",
                 "age": age_days(latest), "limit": 4})
    cur.execute("select max(trade_date), count(*) from minute_bars_unified")
    latest, count = cur.fetchone()
    rows.append({"stage": "수집", "item": "분봉(minute_bars)", "value": f"{latest} · {count:,}행",
                 "age": age_days(latest), "limit": 4})
    cur.execute("""
        select count(*) filter (where volume is null), count(*)
        from minute_bars_unified
        where trade_date >= (select max(trade_date) - 6 from minute_bars_unified)
    """)
    nulls, total = cur.fetchone()
    ratio = (nulls / total) if total else 0.0
    rows.append({"stage": "정제", "item": "분봉 결측(최근 5거래일)", "value": f"{ratio:.0%} ({nulls:,}행)",
                 "age": None, "limit": None, "bad": ratio > 0.3})
    cur.execute("""select count(*) filter (where volume is null), count(*) from minute_bars_unified""")
    nulls_all, total_all = cur.fetchone()
    rows.append({"stage": "정제", "item": "분봉 결측(누적)", "value": f"{(nulls_all/total_all if total_all else 0):.0%} ({nulls_all:,}행)",
                 "age": None, "limit": None})
    cur.execute("select max(trade_date) from foreign_institutional")
    latest = cur.fetchone()[0]
    rows.append({"stage": "수집", "item": "수급(외인/기관)", "value": str(latest), "age": age_days(latest), "limit": 6})
    cur.execute("select max(event_date) from news_events")
    latest = cur.fetchone()[0]
    rows.append({"stage": "수집", "item": "뉴스 이벤트", "value": str(latest), "age": age_days(latest), "limit": 4})
    cur.execute("select to_regclass('public.rt_ticks') is not null")
    if cur.fetchone()[0]:
        cur.execute("select count(*), max(ts) from rt_ticks")
        count, last = cur.fetchone()
        rows.append({"stage": "수집", "item": "실시간 틱(신규)", "value": f"{count:,}건 · {last}",
                     "age": None, "limit": None})
    return rows


def check_feature(cur) -> list[dict]:
    rows = []
    cur.execute("select to_regclass('public.feature_panel') is not null")
    if cur.fetchone()[0]:
        cur.execute("select max(trade_date), count(*) from feature_panel")
        latest, count = cur.fetchone()
        rows.append({"stage": "정제", "item": "피처 패널", "value": f"{latest} · {count:,}행",
                     "age": age_days(latest), "limit": 4})
    cur.execute("""
        select coalesce(sum(cnt - 1), 0) from (
            select count(*) cnt from market_data group by stock_code, trade_date
        ) t where cnt > 1
    """)
    dup = int(cur.fetchone()[0] or 0)
    rows.append({"stage": "정제", "item": "일봉 중복", "value": f"중복 {dup:,}행",
                 "age": None, "limit": None, "bad": bool(dup)})
    return rows


def check_model() -> list[dict]:
    rows = []
    base = "/home/jhshi/analyist_dd/services/xgboost-ml/app/models/champion"
    for name, label in (("auc.txt", "챔피언 AUC(단일)"), ("robust_auc.json", "로버스트 AUC")):
        path = os.path.join(base, name)
        if not os.path.exists(path):
            rows.append({"stage": "학습", "item": label, "value": "없음", "age": None, "limit": None, "bad": True})
            continue
        mtime = datetime.fromtimestamp(os.path.getmtime(path))
        try:
            raw = open(path, encoding="utf-8").read().strip()
            value = json.loads(raw).get("auc_mean") if name.endswith(".json") else float(raw)
        except (ValueError, AttributeError):
            value = raw[:30]
        rows.append({"stage": "학습", "item": label, "value": f"{value} · {mtime:%Y-%m-%d}",
                     "age": (date.today() - mtime.date()).days, "limit": 14})
    return rows


def check_inference() -> tuple[list[dict], dict]:
    rows = []
    feed = {}
    try:
        raw = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(FEED, timeout=8).read().decode()
        feed = json.loads(raw)
    except (OSError, ValueError) as exc:
        rows.append({"stage": "추론", "item": "피드", "value": f"읽기 실패: {type(exc).__name__}",
                     "age": None, "limit": None, "bad": True})
        return rows, feed
    generated = str(feed.get("generated_at") or "")
    age = None
    if generated:
        stamp = datetime.fromisoformat(generated)
        now = datetime.now(stamp.tzinfo) if stamp.tzinfo else datetime.now()
        age = (now - stamp).days
    items = ((feed.get("candidates") or {}).get("daytrading") or {}).get("items") or []
    rows.append({"stage": "추론", "item": "피드 발행", "value": f"{generated} · 단타 {len(items)}건",
                 "age": age, "limit": 2})
    scores = [float(i.get("score") or 0) for i in items]
    unique = len({round(s, 3) for s in scores})
    bad = bool(scores) and unique <= 2
    rows.append({"stage": "추론", "item": "점수 퇴화", "value": f"고유값 {unique}/{len(scores)}",
                 "age": None, "limit": None, "bad": bad})
    return rows, feed


def check_trading() -> list[dict]:
    rows = []
    try:
        raw = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            "http://127.0.0.1:8100/health", timeout=5).read().decode()
        health = json.loads(raw)
        rows.append({"stage": "트레이딩", "item": "크레온 브리지", "value": f"connected={health.get('connected')}",
                     "age": None, "limit": None})
    except (OSError, ValueError) as exc:
        rows.append({"stage": "트레이딩", "item": "크레온 브리지", "value": f"응답 없음({type(exc).__name__})",
                     "age": None, "limit": None})
    try:
        raw = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            "http://127.0.0.1:8200/health", timeout=5).read().decode()
        kis = json.loads(raw)
        rows.append({"stage": "트레이딩", "item": "KIS 브리지", "value": f"ok={kis.get('ok')}", "age": None, "limit": None})
    except (OSError, ValueError):
        rows.append({"stage": "트레이딩", "item": "KIS 브리지", "value": "미기동(정상: 필요시 기동)", "age": None, "limit": None})
    return rows


def main() -> int:
    load_env()
    rows: list[dict] = []
    try:
        conn = db()
        cur = conn.cursor()
    except psycopg2.Error as exc:
        rows.append({"stage": "수집", "item": "DB", "value": f"연결 실패: {exc}", "bad": True})
        conn = None
    if conn is not None:
        for check in (check_collect, check_feature):
            try:
                rows += check(cur)
            except psycopg2.Error as exc:
                conn.rollback()
                rows.append({"stage": "수집", "item": check.__name__, "value": f"질의 실패: {str(exc)[:50]}", "bad": True})
        conn.close()
    rows += check_model()
    inference, feed = check_inference()
    rows += inference
    rows += check_trading()

    problems = 0
    print(f"{'단계':<7}{'항목':<20}{'값':<40}{'상태'}")
    for row in rows:
        status = "OK"
        if row.get("bad"):
            status = "실패"
            problems += 1
        elif row.get("age") is not None and row.get("limit") is not None and row["age"] > row["limit"]:
            status = f"주의(경과 {row['age']}일)"
            problems += 1
        print(f"{row['stage']:<7}{row['item']:<20}{str(row['value'])[:38]:<40}{status}")
    print(f"\n총 {len(rows)}항목 · 문제 {problems}건")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
