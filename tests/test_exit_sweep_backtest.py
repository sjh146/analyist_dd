"""exit_sweep_backtest 순수 함수 DB-free 단위 테스트 (합성 분봉).

커버 대상: 손익분기 목표도달률, 목표 하향 시 도달률 상승(합성 시나리오),
비용 반영(직접/스윕 경로), 판정 3조건, 조합 수·정렬, 진입 없음 경로.
"""
import os
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

import exit_sweep_backtest as es


def test_breakeven_hit_rate():
    assert es.breakeven_hit(0.005, 0.05) == pytest.approx(0.005 / 0.055, rel=1e-9)
    assert es.breakeven_hit(0.01, 0.03) == pytest.approx(0.25, rel=1e-9)
    assert es.breakeven_hit(0.015, 0.02) == pytest.approx(0.015 / 0.035, rel=1e-9)
    assert es.breakeven_hit(0.0075, 0.03) == pytest.approx(0.2, rel=1e-9)


def test_sweep_has_16_distinct_combos():
    c = es.combos()
    assert len(c) == 16
    assert len(set(c)) == 16
    assert c[0] == (0.005, 0.02)
    assert c[-1] == (0.015, 0.08)


def _day_bars(closes, first_tm="0911"):
    base = int(first_tm)
    return [(f"{base + i:04d}", c) for i, c in enumerate(closes)]


def _combo_result(res, stop, target):
    return res[es.combos().index((stop, target))]


def test_lower_target_raises_target_hit():
    bars = _day_bars([10000.0, 10050.0, 10100.0, 10200.0, 10350.0,
                      10300.0, 10250.0, 10100.0])
    res = es.sweep_day(bars, es.combos())
    assert len(res) == 16
    assert _combo_result(res, 0.005, 0.05)[2] == "time"
    assert _combo_result(res, 0.005, 0.03)[2] == "target"
    assert _combo_result(res, 0.005, 0.02)[2] == "target"


def test_cost_deducted_in_trade_return():
    assert es.trade_return(10000.0, 10200.0) == pytest.approx(0.02 - 0.0018, rel=1e-9)


def test_cost_deducted_in_sweep_target_hit():
    bars = _day_bars([10000.0, 10200.0, 10100.0])
    ret = _combo_result(es.sweep_day(bars, es.combos()), 0.005, 0.02)[0]
    assert ret == pytest.approx(0.02 - 0.0018, rel=1e-9)


def _stats(mean, t, target_share):
    return {"n": 6461, "mean": mean, "sd": 0.01, "se": 0.0001, "t": t,
            "ci_lo": None if mean is None else mean - 0.02,
            "ci_hi": None if mean is None else mean + 0.02,
            "win_rate": 0.3, "hold_mean": 120.0, "stop_share": 0.2,
            "target_share": target_share, "time_share": 0.5}


def test_verdict_requires_all_three_conditions():
    breakeven = 0.20
    assert es.sweep_verdict(_stats(0.001, 2.5, 0.35), breakeven) == "채택 후보"
    assert es.sweep_verdict(_stats(-0.001, 2.5, 0.35), breakeven) == "기각"
    assert es.sweep_verdict(_stats(0.001, 1.5, 0.35), breakeven) == "기각"
    assert es.sweep_verdict(_stats(0.001, 2.5, 0.2199), breakeven) == "기각"
    assert es.sweep_verdict(_stats(0.001, None, 0.35), breakeven) == "기각"
    assert es.sweep_verdict(_stats(None, None, None), breakeven) == "기각"


def test_sort_sweep_desc_by_mean():
    rows = [
        {"stop_pct": 0.005, "target_pct": 0.02, "stats": {"mean": 0.001}},
        {"stop_pct": 0.015, "target_pct": 0.08, "stats": {"mean": -0.002}},
        {"stop_pct": 0.01, "target_pct": 0.05, "stats": {"mean": 0.003}},
        {"stop_pct": 0.01, "target_pct": 0.02, "stats": {"mean": None}},
    ]
    out = es.sort_sweep(rows)
    assert [r["stats"]["mean"] for r in out] == [0.003, 0.001, -0.002, None]
    assert out[-1]["stop_pct"] == 0.01


def test_sweep_day_no_entry_returns_empty():
    bars = [("0905", 100.0), ("0910", 101.0)]
    assert es.sweep_day(bars, es.combos()) == []
