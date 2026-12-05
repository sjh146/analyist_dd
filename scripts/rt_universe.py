"""실시간 구독 유니버스 생성 — 오늘의 단타 후보 + 보유 종목.

KIS 실시간 등록은 계좌당 한도가 있어 상위 N개만 쓴다(기본 20).
피드를 못 받으면 어제 후보 파일로 대체하고, 그것도 없으면 빈 파일을 남긴다(수집기가 종료).

사용:
    python3 scripts/rt_universe.py
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

OUT = Path("/home/jhshi/analyist_dd/data/state/rt_universe.txt")
FEED_URLS = (
    "http://127.0.0.1:8090/screener_latest.json",
    "/home/jhshi/analyist_dd/deploy/latest.json",
)
MAX_CODES = 20


def _load_feed(url: str) -> dict | None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        if url.startswith("http"):
            raw = opener.open(url, timeout=8).read().decode("utf-8")
        else:
            raw = Path(url).read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"피드 읽기 실패 {url}: {exc}\n")
        return None
    if isinstance(data, dict) and data.get("candidates"):
        return data
    return None


def fetch_feed() -> dict:
    for url in FEED_URLS:
        data = _load_feed(url)
        if data is not None:
            return data
    return {}


def held_codes() -> list[str]:
    import sqlite3

    path = "/mnt/c/Users/jhshi/trader-agent/journal/trade_journal.sqlite3"
    if not os.path.exists(path):
        return []
    conn = sqlite3.connect(path)
    try:
        rows = conn.execute(
            "select distinct code from trades where exit_ts is null and side='buy'"
        ).fetchall()
        return [str(r[0]) for r in rows if r and r[0]]
    finally:
        conn.close()


def main() -> int:
    feed = fetch_feed()
    items = ((feed.get("candidates") or {}).get("daytrading") or {}).get("items") or []
    codes: list[str] = []
    for item in items:
        code = str(item.get("stock_code") or "").strip()
        if code and code not in codes:
            codes.append(code)
        if len(codes) >= MAX_CODES:
            break
    for code in held_codes():
        if code not in codes:
            codes.insert(0, code)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(codes) + ("\n" if codes else ""), encoding="utf-8")
    source = feed.get("generated_at") or "없음"
    print(f"유니버스 {len(codes)}종목 · 피드 {source} · {OUT}")
    return 0 if codes else 1


if __name__ == "__main__":
    raise SystemExit(main())
