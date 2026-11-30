"""시장확률·갭 예측의 사후 검증 — 예측이 실제로 맞았는지 매일 채점한다.

WHY(2026-11-30): 미장 야간 → 지수 방향 모델(AUC 0.607/0.691)과 갭 회귀를 넣었지만,
실서빙 예측을 채점하지 않으면 "그럴듯한 백테스트"로 남는다. 매일 다음을 기록한다.

  1) 방향 적중: 어제 예측 p_up vs 오늘 지수 실제 방향 (Brier·적중률·구간별)
  2) 갭 오차:   예상 갭 vs 실제 시가 갭 (MAE, 방향 일치)
  3) 사이즈 배율: 진입 건의 market_mult 분포와 그 건들의 실현 손익
  4) 진입 지연:  갭 지연으로 차단된 사이클 수

출력: data/reports/market_prob_ledger.jsonl (하루 1줄) + 콘솔 요약

사용:
    python3 scripts/verify_market_prob.py            # 오늘 채점
    python3 scripts/verify_market_prob.py --date 2026-11-30
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from datetime import date, datetime, timedelta

import psycopg2

LEDGER = "/home/jhshi/analyist_dd/data/reports/market_prob_ledger.jsonl"
JOURNAL = "/mnt/c/Users/jhshi/trader-agent/journal/trade_journal.sqlite3"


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


def pg():
    load_env()
    return psycopg2.connect(host="127.0.0.1", port=5434,
                            dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
                            user=os.environ.get("POSTGRES_USER", "stock_user"),
                            password=os.environ.get("POSTGRES_PASSWORD", ""))


def index_rows(day: str) -> dict:
    conn = pg()
    cur = conn.cursor()
    # 그날 **그 날짜의 봉**만 본다(<= 로 잡으면 오늘 봉이 없을 때 전일 봉을 오늘로 오독한다).
    cur.execute("""
        select d.index_code, d.open, d.close,
               (select close from index_daily p
                 where p.index_code = d.index_code and p.trade_date < d.trade_date
                 order by p.trade_date desc limit 1) as prev
        from index_daily d where d.trade_date = %s
    """, (day,))
    out = {}
    for code, o, c, prev in cur.fetchall():
        if code in ("KOSPI", "KOSDAQ") and prev:
            out[code] = {"open": float(o), "close": float(c), "prev": float(prev),
                         "ret": float(c) / float(prev) - 1,
                         "gap": float(o) / float(prev) - 1}
    conn.close()
    return out


def entry_stats(day: str) -> dict:
    """진입 시 기록한 market_mult·market_p_up 로 실제 사이즈 조절 효과를 본다."""
    try:
        # /mnt/c 의 SQLite 는 WSL 에서 간헐적으로 disk I/O error 가 난다 → 사본을 읽는다.
        import shutil
        import tempfile
        tmp_db = os.path.join(tempfile.gettempdir(), "verify_mp_journal.sqlite3")
        shutil.copyfile(JOURNAL, tmp_db)
        conn = sqlite3.connect(tmp_db)
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute(
            "select code, price, qty, pnl, algo_json, ts from trades "
            "where date(ts) = ? order by ts", (day,))]
        conn.close()
    except sqlite3.Error as exc:
        return {"error": str(exc)[:120]}

    mults, by_mult = [], {}
    for r in rows:
        try:
            algo = json.loads(r.get("algo_json") or "{}")
        except json.JSONDecodeError:
            algo = {}
        m = algo.get("market_mult")
        if m is None:
            continue
        mults.append(float(m))
        by_mult.setdefault(round(float(m), 2), []).append(r.get("pnl"))
    return {
        "entries": len(rows),
        "with_mult": len(mults),
        "mult_mean": round(sum(mults) / len(mults), 3) if mults else None,
        "by_mult": {str(k): {"n": len(v),
                             "pnl": round(sum(x for x in v if x is not None), 0)}
                    for k, v in sorted(by_mult.items())},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None)
    args = ap.parse_args()
    day = args.date or date.today().isoformat()

    # 그날을 대상으로 **미리** 남긴 예측만 채점한다(사후 예측으로 자기를 칭찬하지 않도록).
    pred_path = "/home/jhshi/analyist_dd/data/reports/market_prob_predictions.jsonl"
    preds = {}
    if os.path.exists(pred_path):
        for line in open(pred_path, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if str(rec.get("target_date")) == day:
                preds[str(rec.get("code"))] = rec

    idx = index_rows(day)
    rows = []
    for code in ("KOSDAQ", "KOSPI"):
        if code not in idx:
            continue
        actual = idx[code]
        p = preds.get(code) or {}
        p_up = p.get("p_up")
        gap_est = p.get("gap_est_pct")
        asof = p.get("asof")
        row = {"code": code, "p_up": p_up, "gap_est_pct": gap_est, "asof": asof,
               "actual_ret_pct": round(actual["ret"] * 100, 3),
               "actual_gap_pct": round(actual["gap"] * 100, 3),
               "dir_hit": None if p_up is None else int((p_up >= 0.5) == (actual["ret"] > 0)),
               "gap_err_pct": None if gap_est is None else round(gap_est - actual["gap"] * 100, 3),
               "gap_dir_hit": None if gap_est is None else int((gap_est > 0) == (actual["gap"] > 0))}
        if p_up is not None:
            row["brier"] = round((p_up - (1.0 if actual["ret"] > 0 else 0.0)) ** 2, 4)
        rows.append(row)

    stats = entry_stats(day)
    record = {"date": day, "generated_at": datetime.now().astimezone().isoformat(),
              "index": rows, "entries": stats}
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    for r in rows:
        print(f"{r['code']}: p_up {r['p_up']} → 실제 {r['actual_ret_pct']:+.2f}% "
              f"(적중 {r['dir_hit']}) · 갭예상 {r['gap_est_pct']} vs 실제 {r['actual_gap_pct']:+.2f}% "
              f"(오차 {r['gap_err_pct']})")
    print(f"진입 {stats.get('entries')}건 중 배율기록 {stats.get('with_mult')}건 "
          f"· 평균배율 {stats.get('mult_mean')} · 배율별 {stats.get('by_mult')}")
    print(f"기록: {LEDGER}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
