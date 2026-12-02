"""screener_selection_validation 순수 함수 DB-free 단위 테스트.

커버 대상: signal_date→D+1 매핑(next_trading_day/select_signal_dates),
top20 코드 파싱(빈 items·중복·형식 방어), 두 표본 차이 통계(Welch), 판정 임계.
"""
import math
import os
import statistics
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

import screener_selection_validation as ssv


def test_next_trading_day_mapping():
    days = ["2026-11-27", "2026-11-30", "2026-12-01"]
    assert ssv.next_trading_day(days, "2026-11-27") == "2026-11-30"
    assert ssv.next_trading_day(days, "2026-11-30") == "2026-12-01"
    assert ssv.next_trading_day(days, "2026-12-01") is None
    assert ssv.next_trading_day(days, "2026-11-28") is None


def test_select_signal_dates_excludes_latest_when_d1_absent():
    trading = ["2026-11-25", "2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01"]
    minute = {"2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01"}
    assert ssv.select_signal_dates(trading, minute, 3) == \
        ["2026-11-26", "2026-11-27", "2026-11-30"]


def test_select_signal_dates_caps_days_and_preserves_order():
    trading = [f"2026-11-1{i}" for i in range(0, 9)]
    assert ssv.select_signal_dates(trading, set(trading), 4) == \
        ["2026-11-14", "2026-11-15", "2026-11-16", "2026-11-17"]


def test_select_signal_dates_skips_holiday_gaps_in_minutes():
    trading = ["2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01"]
    minute = {"2026-11-30", "2026-12-01"}
    assert ssv.select_signal_dates(trading, minute, 2) == ["2026-11-27", "2026-11-30"]


def test_parse_top_codes_empty_items():
    codes, n, bad = ssv.parse_top_codes({"items": []}, "2026-11-30")
    assert codes == []
    assert n == 0
    assert bad == 0
    assert ssv.parse_top_codes({"generated_at": "x"}, "2026-11-30") == ([], 0, 0)


def test_parse_top_codes_dedups_and_skips_bad_items():
    payload = {"items": [
        {"stock_code": "016600", "signal_date": "2026-11-30"},
        {"stock_code": "016600", "signal_date": "2026-11-30"},
        {"stock_code": "   ", "signal_date": "2026-11-30"},
        {"stock_code": 12345, "signal_date": "2026-11-30"},
        {"signal_date": "2026-11-30"},
        "not-a-dict",
        {"stock_code": "045340", "signal_date": "2026-11-30"},
    ]}
    codes, n, bad = ssv.parse_top_codes(payload, "2026-11-30")
    assert codes == ["016600", "045340"]
    assert n == 7
    assert bad == 4


def test_parse_top_codes_rejects_wrong_signal_date():
    payload = {"items": [
        {"stock_code": "016600", "signal_date": "2026-11-27"},
        {"stock_code": "045340", "signal_date": "2026-11-30"},
    ]}
    codes, n, bad = ssv.parse_top_codes(payload, "2026-11-30")
    assert codes == ["045340"]
    assert n == 2
    assert bad == 1


def test_two_sample_diff_welch_hand_computed():
    a = [0.01, 0.02, 0.03, 0.04]
    b = [0.0, 0.005, 0.01]
    diff, t, lo, hi = ssv.two_sample_diff(a, b)
    ma, mb = statistics.fmean(a), statistics.fmean(b)
    se = math.sqrt(statistics.variance(a) / 4 + statistics.variance(b) / 3)
    assert diff == pytest.approx(ma - mb)
    assert t == pytest.approx((ma - mb) / se)
    assert lo == pytest.approx(ma - mb - 1.96 * se)
    assert hi == pytest.approx(ma - mb + 1.96 * se)


def test_two_sample_diff_none_for_tiny_or_zero_variance_samples():
    assert ssv.two_sample_diff([0.01], [0.01, 0.02]) == (None, None, None, None)
    assert ssv.two_sample_diff([], []) == (None, None, None, None)
    assert ssv.two_sample_diff([0.01, 0.01], [0.02, 0.02]) == (None, None, None, None)


def test_judge_selection_adopts_strong_edge():
    assert ssv.judge_selection(0.003, 2.5) == "선별 엣지 있음"
    assert ssv.judge_selection(0.002, 1.96) == "선별 엣지 있음"


def test_judge_selection_rejects_small_diff_or_weak_t():
    assert ssv.judge_selection(0.001, 5.0) == "선별 엣지 없음"
    assert ssv.judge_selection(0.003, 1.5) == "선별 엣지 없음"
    assert ssv.judge_selection(-0.004, -3.0) == "선별 엣지 없음"
    assert ssv.judge_selection(0.003, None) == "선별 엣지 없음"
    assert ssv.judge_selection(None, None) == "선별 엣지 없음"
