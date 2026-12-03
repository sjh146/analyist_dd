"""macro_backfill 월간(CPI/PPI) 수집 창 — 짧은 --start 로도 최신 발표월을 포함해야 한다.

실측 2026-12-03: 크론 래퍼(macro_daily.sh)는 --start=D-10 을 넘기고, PPI 최신 발표월은
2026-10 이다. 창 202611~202612 에는 PPI 행이 없어 ECOS 가 INFO-200 을 돌려주고, 그 실패가
2026-09 하순부터 매일 반복되어 PPI 가 2026-08 에 동결됐다(값은 이미 공표돼 있었다).
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import macro_backfill as mb  # noqa: E402


def test_monthly_series_floor_lookback(monkeypatch):
    calls = []

    def fake_fetch(start, end, key, stat_code, cycle, item):
        calls.append((start, end, stat_code, cycle, item))
        return {date(2026, 10, 1): 129.43}

    monkeypatch.setattr(mb, "ecos_api_key", lambda: "test-key")
    monkeypatch.setattr(mb, "fetch_ecos_series", fake_fetch)

    results, failures = mb.build_ecos_series(
        date(2026, 11, 23), date(2026, 12, 3), wanted={"PPI"}
    )

    assert failures == []
    assert results["PPI"] == {date(2026, 10, 1): 129.43}
    assert len(calls) == 1
    start, end, stat_code, cycle, _item = calls[0]
    assert cycle == "M"
    assert end == date(2026, 12, 3)
    assert start <= date(2024, 12, 1)
    assert start == date(end.year - mb.MONTHLY_LOOKBACK_YEARS, end.month, 1)


def test_daily_series_keeps_requested_start(monkeypatch):
    calls = []

    def fake_fetch(start, end, key, stat_code, cycle, item):
        calls.append((start, end, cycle))
        return {}

    monkeypatch.setattr(mb, "ecos_api_key", lambda: "test-key")
    monkeypatch.setattr(mb, "fetch_ecos_series", fake_fetch)

    mb.build_ecos_series(date(2026, 11, 23), date(2026, 12, 3), wanted={"기준금리"})

    assert calls == [(date(2026, 1, 1), date(2026, 12, 3), "D")]
