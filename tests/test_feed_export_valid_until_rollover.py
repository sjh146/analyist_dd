"""valid_until 롤오버 — 15:30 이후 발행본이 '태어날 때 만료'되지 않아야 한다.

왜 (실측 2026-12-01): ``valid_until_for`` 가 ``publish_dt`` 날짜의 15:30 을 그대로 썼다.
20:30 발행본은 valid_until=당일 15:30(5시간 전) → 소비자 ``runner.rules.stale_candidates``
가 close 20건·daytrading 20건을 전량 stale 처리(트레이더 로그
``PRE filter daytrading: 20 -> 0 (stale/blocked 20)``). 08:40 재발행이 실패하면 그날
매매가 0건이 되는 구조였다. 리뷰보드 승인(2026-12-01)으로 발행측에서 롤오버한다.
"""
import os
import sys
from datetime import datetime

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import feed_export as fe  # noqa: E402


def _dt(*args):
    return datetime(*args, tzinfo=fe.KST)


def test_intraday_publish_keeps_same_day_window():
    assert fe.valid_until_for("close", None, _dt(2026, 12, 2, 8, 20)) == "2026-12-02T15:30:00+09:00"
    assert fe.valid_until_for("daytrading", "2026-12-01", _dt(2026, 12, 2, 14, 10)) == (
        "2026-12-02T15:30:00+09:00")


def test_evening_publish_rolls_to_next_trading_day():
    assert fe.valid_until_for("close", None, _dt(2026, 12, 2, 20, 30)) == "2026-12-03T15:30:00+09:00"
    assert fe.valid_until_for("daytrading", "2026-12-02", _dt(2026, 12, 2, 20, 30)) == (
        "2026-12-03T15:30:00+09:00")


def test_exact_close_time_counts_as_expired():
    assert fe.valid_until_for("close", None, _dt(2026, 12, 2, 15, 30)) == "2026-12-03T15:30:00+09:00"


def test_friday_evening_publish_skips_weekend():
    assert fe.valid_until_for("daytrading", None, _dt(2026, 12, 4, 20, 30)) == "2026-12-07T15:30:00+09:00"


def test_evening_publish_skips_krx_holiday(monkeypatch):
    monkeypatch.setattr(fe, "is_krx_holiday", lambda day: day.isoformat() == "2026-12-03")
    assert fe.valid_until_for("daytrading", None, _dt(2026, 12, 2, 20, 30)) == "2026-12-04T15:30:00+09:00"


def test_swing_window_ignores_publish_time():
    assert fe.valid_until_for("swing", "2026-12-01", _dt(2026, 12, 2, 8, 20)) == (
        "2026-12-06T15:30:00+09:00")
    assert fe.valid_until_for("swing", "2026-12-01", _dt(2026, 12, 2, 20, 30)) == (
        "2026-12-06T15:30:00+09:00")
