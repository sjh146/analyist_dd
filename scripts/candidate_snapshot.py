"""피드 후보 스냅샷 적재 — 유동성·점수·모델확률을 발행 시점 값으로 보존한다.

왜 필요한가:
  트레이더 저널의 algo_json.candidate 에는 atr_pct/edge/score 만 남고 trading_value 가 없다(A등급 코드).
  그래서 "유동성 구간별 기대값"을 사후에 물으려면 DB 일봉 거래대금으로 역산해야 하고,
  표본이 17건까지 줄어 판정이 불가능했다(2026-12-01 실측).

  피드 JSON(reports/daytrading_latest.json)에는 trading_value 가 이미 있다.
  발행 시점 값을 append-only 로 쌓아두면 나중에 (날짜, 종목) 조인으로 정확히 분석할 수 있다.

동작:
  · daytrading_latest.json (+ swing/close 있으면 함께) 을 읽어 data/reports/candidate_snapshot.jsonl 에 append
  · (generated_at, screener, stock_code) 중복은 건너뛴다 (크론 재실행 안전)
  · 절대 덮어쓰지 않는다 — append only. 실패 시 아무것도 쓰지 않는다.

사용:
  /usr/bin/python3 scripts/candidate_snapshot.py
  /usr/bin/python3 scripts/candidate_snapshot.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from datetime import datetime

LOG = logging.getLogger("candidate_snapshot")
PROJ = "/home/jhshi/analyist_dd"
OUT = os.path.join(PROJ, "data", "reports", "candidate_snapshot.jsonl")
SOURCES = {
    "daytrading": os.path.join(PROJ, "reports", "daytrading_latest.json"),
    "swing": os.path.join(PROJ, "reports", "swing_latest.json"),
    "close": os.path.join(PROJ, "reports", "close_latest.json"),
}
KEEP = (
    "stock_code", "stock_name", "score", "score_kind", "rank", "signal_date",
    "trading_value", "volume", "model_prob", "ml_prob", "slope_permille",
    "volume_ratio", "sector", "reason",
)


def load_payload(path: str) -> dict | None:
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        LOG.warning("읽기 실패 %s: %s", path, exc)
        return None


def iter_items(payload: dict):
    for key in ("items", "candidates"):
        rows = payload.get(key)
        if isinstance(rows, list):
            yield from rows


def existing_keys(path: str) -> set[tuple[str, str, str]]:
    keys: set[tuple[str, str, str]] = set()
    if not os.path.exists(path):
        return keys
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError as exc:
                LOG.warning("기존 스냅샷 손상 행 건너뜀: %s", exc)
                continue
            keys.add((str(d.get("generated_at")), str(d.get("screener")), str(d.get("stock_code"))))
    return keys


def collect() -> list[dict]:
    out: list[dict] = []
    for screener, path in SOURCES.items():
        payload = load_payload(path)
        if not payload:
            continue
        generated_at = str(payload.get("generated_at") or payload.get("date") or "")
        feed_date = str(payload.get("date") or "")[:10]
        if not feed_date and generated_at:
            feed_date = generated_at[:10]
        for row in iter_items(payload):
            code = row.get("stock_code")
            if not code:
                continue
            rec = {
                "captured_at": datetime.now().isoformat(timespec="seconds"),
                "screener": screener,
                "generated_at": generated_at,
                "feed_date": feed_date,
            }
            for k in KEEP:
                if k in row:
                    rec[k] = row[k]
            out.append(rec)
    return out


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    rows = collect()
    if not rows:
        LOG.warning("스냅샷할 후보 없음 (피드 산출물 미존재 또는 빈 items)")
        return 1

    seen = existing_keys(OUT)
    fresh = [r for r in rows if (r["generated_at"], r["screener"], str(r["stock_code"])) not in seen]

    by_screener: dict[str, int] = {}
    for r in fresh:
        by_screener[r["screener"]] = by_screener.get(r["screener"], 0) + 1
    LOG.info("수집 %d건 / 신규 %d건 %s", len(rows), len(fresh), by_screener)

    if args.dry_run:
        for r in fresh[:5]:
            tv = r.get("trading_value")
            tv_eok = f"{float(tv)/1e8:,.1f}억" if tv else "?"
            LOG.info("  [dry] %s %s %s tv=%s", r["screener"], r["stock_code"], r.get("stock_name"), tv_eok)
        return 0

    if not fresh:
        LOG.info("신규 없음 (이미 적재된 발행본)")
        return 0

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "a", encoding="utf-8") as f:
        for r in fresh:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    LOG.info("적재 완료 → %s (누적 %d줄)", OUT, len(seen) + len(fresh))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
