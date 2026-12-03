"""모의(dry-run) 신호 평가 — 실주문 없이 진입 필터의 기대값을 분봉으로 채점한다.

WHY(2026-12-03): 누적 단타 41건이 gross +2,607 / fees 2,999 = net -392 였고 +8% 목표 도달은
0건이었다. 규칙을 실돈으로 계속 검증하는 대신, 루프를 dry-run 으로 돌려 **계획만** 남기고
그 계획을 분봉 경로에 대보아 "이 진입이었으면 어떻게 됐을까"를 매일 채점한다.

입력: journal `decisions` 의 plan_json (dry-run 이어도 계획은 기록된다)
      + minute_bars_unified (당일 23:00 적재 후 평가)
출력: 표준출력 요약 + data/reports/paper_signals.jsonl 누적

사용:
    python3 scripts/evaluate_paper_signals.py            # 어제까지 미평가분
    python3 scripts/evaluate_paper_signals.py --days 14
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from datetime import date, timedelta

DB = "/mnt/c/Users/jhshi/trader-agent/journal/trade_journal.sqlite3"
OUT = "/home/jhshi/analyist_dd/data/reports/paper_signals.jsonl"


def load_env(path: str = "/home/jhshi/analyist_dd/.env") -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _db_copy() -> str:
    """WAL sqlite 를 WSL 에서 직접 열면 disk I/O error 가 난다(알려진 제약).

    Windows 프로세스가 잡고 있는 WAL 파일은 drvfs 잠금 때문에 읽기 전용으로도 열리지 않는다.
    그래서 db·wal·shm 세 파일을 임시 디렉터리로 복사한 뒤 그 사본을 연다.
    """
    import shutil
    import tempfile
    tmpdir = tempfile.mkdtemp(prefix="paper-eval-")
    dst = os.path.join(tmpdir, "j.sqlite3")
    shutil.copy2(DB, dst)
    for suffix in ("-wal", "-shm"):
        src = DB + suffix
        if os.path.exists(src):
            shutil.copy2(src, dst + suffix)
    return dst


def planned_entries(days: int) -> list[dict]:
    conn = sqlite3.connect(_db_copy())
    conn.row_factory = sqlite3.Row
    since = (date.today() - timedelta(days=days)).isoformat()
    rows = conn.execute(
        "select ts, code, name, screener, plan_json from decisions"
        " where plan_json is not null and plan_json != 'null' and date(ts) >= ?"
        " order by ts", (since,)).fetchall()
    conn.close()
    out = []
    for r in rows:
        try:
            plan = json.loads(r["plan_json"])
        except (TypeError, ValueError):
            continue
        if plan.get("side") != "buy":
            continue
        out.append({"ts": r["ts"], "code": r["code"], "name": r["name"],
                    "screener": r["screener"], "plan": plan})
    return out


def bars_for(day: str, code: str) -> list[tuple[int, float]]:
    import psycopg2
    conn = psycopg2.connect(host="127.0.0.1", port=5434,
                            dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
                            user=os.environ.get("POSTGRES_USER", "stock_user"),
                            password=os.environ.get("POSTGRES_PASSWORD", ""))
    try:
        cur = conn.cursor()
        cur.execute("""select time, close_price::float8 from minute_bars_unified
                       where stock_code=%s and trade_date=%s order by time""",
                    (code, day))
        return [(int(t), float(p)) for t, p in cur.fetchall() if p]
    finally:
        conn.close()


def _hhmm(t: int) -> int:
    """분봉 time(int, HHMM 또는 HHMMSS) → HHMM."""
    digits = str(int(t))
    return int(digits[:4]) if len(digits) >= 4 else int(t)


def grade(plan: dict, bars: list[tuple[int, float]], entry_hhmm: int) -> dict | None:
    price = plan.get("price")
    stop = plan.get("stop_pct")
    tp = plan.get("tp_pct")
    if not price or not bars or not stop or not tp:
        return None
    px = float(price)
    stop_px, tp_px = px * (1 - float(stop)), px * (1 + float(tp))
    # 진입 시각 이후 봉만 본다 — 09:00 부터 보면 진입 전 오전 저점에 손절로 오판한다.
    after = [p for (t, p) in bars if _hhmm(t) >= entry_hhmm]
    if not after:
        return None
    bars = after
    for idx, p in enumerate(bars[:90]):
        if p <= stop_px:
            return {"outcome": "stop", "ret_pct": -float(stop) * 100, "bars": idx + 1}
        if p >= tp_px:
            return {"outcome": "target", "ret_pct": float(tp) * 100, "bars": idx + 1}
    last = bars[min(len(bars) - 1, 89)]
    return {"outcome": "time", "ret_pct": (last / px - 1) * 100, "bars": min(len(bars), 90)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--cost", type=float, default=0.23)
    args = ap.parse_args()
    load_env()

    entries = planned_entries(args.days)
    done = set()
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as fh:
            for line in fh:
                try:
                    done.add(json.loads(line)["key"])
                except (ValueError, KeyError):
                    continue

    graded, skipped = [], 0
    for e in entries:
        day = e["ts"][:10]
        key = f"{e['ts']}|{e['code']}"
        if key in done:
            continue
        bars = bars_for(day, e["code"])
        g = grade(e["plan"], bars, int(e["ts"][11:16].replace(":", "")))
        if g is None:
            skipped += 1
            continue
        rec = {"key": key, "day": day, "code": e["code"], "name": e["name"],
               "screener": e["screener"], **g,
               "net_pct": round(g["ret_pct"] - args.cost, 3)}
        graded.append(rec)

    if graded:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "a", encoding="utf-8") as fh:
            for rec in graded:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    allrec = []
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as fh:
            for line in fh:
                try:
                    allrec.append(json.loads(line))
                except ValueError:
                    continue

    print(f"이번 평가 {len(graded)}건 · 누적 {len(allrec)}건 (분봉 없음 {skipped}건)")
    if allrec:
        net = [r["net_pct"] for r in allrec]
        wins = [x for x in net if x > 0]
        print(f"  누적 기대값 {sum(net)/len(net):+.3f}%/건 · 승률 {len(wins)/len(net)*100:.0f}%")
        for oc in ("target", "stop", "time"):
            sub = [r for r in allrec if r["outcome"] == oc]
            if sub:
                print(f"  {oc:<7} {len(sub):>4}건 ({len(sub)/len(allrec)*100:>4.0f}%)"
                      f" 평균 {sum(r['net_pct'] for r in sub)/len(sub):+.2f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
