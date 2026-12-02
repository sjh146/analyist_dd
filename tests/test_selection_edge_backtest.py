"""selection_edge_backtest 순수 함수 DB-free 단위 테스트 (합성 일봉).

커버 대상: ATR14 계산, 5분위 분할(동점 처리), Q5-Q1 스프레드,
판정 3조건(단조성·스프레드·t), 피처 계산(전일까지 이력만 사용 — 미래정보 금지),
Pearson 상관.
"""
import os
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

import selection_edge_backtest as seb


def _ohlc_bars(n, close0=100.0, close_step=1.0, spread=5.0, volume0=1000.0):
    rows = []
    for i in range(n):
        close = close0 + close_step * i
        rows.append((close + spread, close - spread, close, volume0 + i))
    return rows


def test_atr14_pct_mean_of_14_true_ranges():
    window = [(h, l, c) for h, l, c, _ in _ohlc_bars(15)]
    out = seb.atr14_pct(window)
    assert out is not None
    assert out == pytest.approx(10.0 / 114.0 * 100.0)


def test_atr14_pct_uses_gap_when_larger_than_hl_range():
    window = [(100.0 + 20 * i + 1.0, 100.0 + 20 * i - 1.0, 100.0 + 20 * i)
              for i in range(15)]
    out = seb.atr14_pct(window)
    assert out is not None
    assert out == pytest.approx(21.0 / 380.0 * 100.0)


def test_atr14_pct_rejects_short_or_invalid_window():
    assert seb.atr14_pct([(1.0, 1.0, 1.0)] * 14) is None
    assert seb.atr14_pct([(1.0, 1.0, 0.0)] * 15) is None
    assert seb.atr14_pct([(None, 1.0, 1.0)] * 15) is None


def test_quintile_labels_keeps_ties_together():
    labels = seb.quintile_labels([1.0, 2.0, 2.0, 3.0, 4.0])
    assert labels == [0, 1, 1, 3, 4]
    assert labels[1] == labels[2]


def test_quintile_labels_all_equal_and_even_counts():
    assert seb.quintile_labels([7.0] * 9) == [0] * 9
    labels = seb.quintile_labels(list(range(10)))
    assert sorted(set(labels)) == [0, 1, 2, 3, 4]
    assert [labels.count(q) for q in range(5)] == [2, 2, 2, 2, 2]
    assert seb.quintile_labels([]) == []


def test_spread_pct_q5_minus_q1():
    assert seb.spread_pct(0.001, 0.003) == pytest.approx(0.2)
    assert seb.spread_pct(None, 0.003) is None
    assert seb.spread_pct(0.003, None) is None


def _qstats(means, ts):
    return [{"mean": m, "t": t} for m, t in zip(means, ts)]


def test_judge_adopts_only_when_all_three_conditions():
    ok = seb.judge_feature(
        _qstats([0.001, 0.002, 0.003, 0.004, 0.006],
                [None, None, None, None, 2.5]), 1)
    assert ok["adopted"]
    assert ok["failed"] == []
    assert ok["spread_pct"] == pytest.approx(0.5)


def test_judge_rejects_on_spread_below_threshold():
    out = seb.judge_feature(
        _qstats([0.001, 0.002, 0.003, 0.004, 0.0029],
                [None, None, None, None, 2.5]), 1)
    assert not out["adopted"]
    assert "스프레드" in out["failed"]
    assert out["spread_pct"] == pytest.approx(0.19)


def test_judge_rejects_on_non_monotone_and_t():
    nonmono = seb.judge_feature(
        _qstats([0.001, 0.004, 0.003, 0.004, 0.006],
                [None, None, None, None, 2.5]), 0)
    assert not nonmono["adopted"]
    assert "단조성" in nonmono["failed"]
    low_t = seb.judge_feature(
        _qstats([0.001, 0.002, 0.003, 0.004, 0.006],
                [None, None, None, None, 1.5]), 1)
    assert not low_t["adopted"]
    assert "t" in low_t["failed"]
    none_t = seb.judge_feature(
        _qstats([0.001, 0.002, 0.003, 0.004, 0.006], [None] * 5), 1)
    assert not none_t["adopted"]
    assert "t" in none_t["failed"]


def test_judge_decreasing_direction_fails_literal_spread_sign():
    dec = seb.judge_feature(
        _qstats([0.006, 0.004, 0.003, 0.002, 0.001], [2.5, None, None, None, None]), -1)
    assert not dec["adopted"]
    assert dec["spread_pct"] == pytest.approx(-0.5)
    assert "스프레드" in dec["failed"]


def _daily_rows(n):
    rows = []
    for i in range(n):
        close = 100.0 + i
        rows.append((close + 1.0, close + 5.0, close - 5.0, close,
                     1000.0 + i, 5_000_000_000.0 + i * 1_000_000.0))
    return rows


def test_compute_features_uses_only_history_up_to_prev_day():
    rows = _daily_rows(25)
    rows.append((200.0, 210.0, 190.0, 205.0, 9999.0, 9_000_000_000.0))
    feats = seb.compute_features(rows, 25)
    assert feats is not None
    assert feats["gap_pct"] == pytest.approx((200.0 / 124.0 - 1.0) * 100.0)
    assert feats["ret20_pct"] == pytest.approx((124.0 / 104.0 - 1.0) * 100.0)
    assert feats["vol_ratio"] == pytest.approx(1024.0 / 1013.5)
    assert feats["atr14_pct"] == pytest.approx(10.0 / 124.0 * 100.0)
    assert feats["tv_eok"] == pytest.approx(5_024_000_000.0 / 1e8)


def test_compute_features_rejects_short_history_and_missing_open():
    rows = _daily_rows(20)
    assert seb.compute_features(rows, 19) is None
    rows = _daily_rows(25)
    rows.append((None, 210.0, 190.0, 205.0, 9999.0, 9_000_000_000.0))
    assert seb.compute_features(rows, 25) is None


def test_pearson_perfect_and_constant():
    assert seb.pearson([1.0, 2.0, 3.0], [2.0, 4.0, 6.0]) == pytest.approx(1.0)
    assert seb.pearson([1.0, 2.0, 3.0], [5.0, 5.0, 5.0]) is None
    assert seb.pearson([1.0, 2.0], [1.0]) is None
