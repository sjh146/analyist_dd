"""overnight_backtest 순수 함수 DB-free 단위 테스트 (합성 일봉 행).

커버 대상: S1/S2/S3 수익률·비용, 상하한가 제외(경계 포함), 그 외 제외 사유,
판정 3조건, 통계(평균/sd/t/CI), 등락률 5분위 방향, D+5 출구 없음, 행 변환 chg 계산.
"""
import os
import statistics
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

import overnight_backtest as ob


def _row(**over):
    row = {
        "stock_code": "000001", "d": "2023-01-03", "close": 10000.0,
        "trading_value": 10_000_000_000.0, "prev_close": 10000.0,
        "next_open": 10050.0, "next_close": 10100.0, "close_d5": 10300.0,
        "chg": 0.0, "has_next": True,
    }
    row.update(over)
    return row


def test_s1_return_close_to_next_open():
    ret, hold = ob.variant_return(_row(), "S1")
    assert ret == pytest.approx(10050.0 / 10000.0 - 1.0 - 0.0018, rel=1e-9)
    assert hold == 1


def test_s2_s3_return_and_cost_deducted():
    ret2, hold2 = ob.variant_return(_row(), "S2")
    assert ret2 == pytest.approx(0.01 - 0.0018, rel=1e-9)
    assert hold2 == 1
    ret3, hold3 = ob.variant_return(_row(), "S3")
    assert ret3 == pytest.approx(0.03 - 0.0018, rel=1e-9)
    assert hold3 == 5


def test_trade_return_matches_variant():
    assert ob.trade_return(10000.0, 10200.0) == pytest.approx(0.02 - 0.0018, rel=1e-9)


def test_limit_up_down_excluded_inclusive():
    min_tv = 5_000_000_000.0
    assert ob.classify_day(_row(chg=0.25), min_tv) == ("excluded", "chg_up")
    assert ob.classify_day(_row(chg=0.30), min_tv) == ("excluded", "chg_up")
    assert ob.classify_day(_row(chg=-0.25), min_tv) == ("excluded", "chg_down")
    assert ob.classify_day(_row(chg=-0.30), min_tv) == ("excluded", "chg_down")
    assert ob.classify_day(_row(chg=0.2499), min_tv) == ("ok", None)
    assert ob.classify_day(_row(chg=-0.2499), min_tv) == ("ok", None)


def test_other_exclusion_reasons_first_failure_wins():
    min_tv = 5_000_000_000.0
    assert ob.classify_day(_row(close=999.9), min_tv) == ("excluded", "close_low")
    assert ob.classify_day(_row(trading_value=4_999_999_999.0), min_tv) == ("excluded", "tv_low")
    assert ob.classify_day(_row(has_next=False), min_tv) == ("excluded", "no_next_day")
    assert ob.classify_day(_row(chg=None, prev_close=None), min_tv) == ("excluded", "no_prev_close")


def test_judge_requires_all_three_conditions():
    stats = {"n": 1000, "mean": 0.001, "sd": 0.01, "t": 2.5,
             "ci_lo": 0.0004, "ci_hi": 0.0016, "win_rate": 0.51, "hold_mean": 1.0}
    yearly = {"2023": 0.001, "2024": 0.001, "2025": 0.002, "2026": -0.001}
    verdict, flags, pos = ob.judge(stats, yearly)
    assert verdict == "채택 후보"
    assert flags == {"mean_gt0": True, "t_signif": True, "years_pos_3plus": True}
    assert pos == 3
    verdict, flags, pos = ob.judge(stats, {"2023": 0.001, "2024": 0.001,
                                           "2025": -0.001, "2026": -0.001})
    assert verdict == "기각"
    assert flags["years_pos_3plus"] is False
    assert pos == 2
    assert ob.judge({**stats, "mean": -0.001}, yearly)[0] == "기각"
    assert ob.judge({**stats, "t": 1.5}, yearly)[0] == "기각"
    verdict, flags, pos = ob.judge(stats, {"2023": 0.001, "2024": 0.001,
                                           "2025": None, "2026": None})
    assert verdict == "기각"
    assert pos == 2


def test_stats_for_sample_values():
    s = ob.stats_for([0.01, 0.02, 0.03], [1, 1, 5])
    assert s["n"] == 3
    assert s["mean"] == pytest.approx(0.02, rel=1e-12)
    sd = statistics.stdev([0.01, 0.02, 0.03])
    se = sd / 3 ** 0.5
    assert s["sd"] == pytest.approx(sd, rel=1e-12)
    assert s["t"] == pytest.approx(0.02 / se, rel=1e-12)
    assert s["ci_lo"] == pytest.approx(0.02 - 1.96 * se, rel=1e-12)
    assert s["ci_hi"] == pytest.approx(0.02 + 1.96 * se, rel=1e-12)
    assert s["win_rate"] == pytest.approx(1.0, rel=1e-12)
    assert s["hold_mean"] == pytest.approx(7.0 / 3.0, rel=1e-12)


def test_stats_for_empty_and_single():
    s0 = ob.stats_for([], [])
    assert s0["n"] == 0
    assert s0["mean"] is None and s0["t"] is None
    s1 = ob.stats_for([0.01], [1])
    assert s1["mean"] == pytest.approx(0.01, rel=1e-12)
    assert s1["t"] is None


def test_quintiles_direction_momentum_vs_reversal():
    chgs = [0.10 + i * 0.01 for i in range(10)]
    up_rets = [0.001 * i for i in range(10)]
    rows, direction = ob.quintile_summary(chgs, up_rets)
    assert len(rows) == 5
    assert [r["n"] for r in rows] == [2, 2, 2, 2, 2]
    assert rows[0]["chg_max"] == pytest.approx(0.11, rel=1e-12)
    assert rows[4]["chg_min"] == pytest.approx(0.18, rel=1e-12)
    assert direction == "모멘텀(고등락률 다음날 강함)"
    down_rets = list(reversed(up_rets))
    rows2, direction2 = ob.quintile_summary(chgs, down_rets)
    assert direction2 == "역추세(고등락률 다음날 약함)"
    assert rows2[4]["mean"] < rows2[0]["mean"]


def test_s3_missing_exit_returns_none():
    assert ob.variant_return(_row(close_d5=None), "S3") is None
    ret, _ = ob.variant_return(_row(close_d5=None), "S1")
    assert ret == pytest.approx(10050.0 / 10000.0 - 1.0 - 0.0018, rel=1e-9)


def test_make_row_computes_chg_and_has_next():
    t = ("000001", "2023-01-03", 12500.0, 6_000_000_000.0,
         10000.0, 12400.0, 12600.0, 13000.0)
    row = ob.make_row(t)
    assert row["chg"] == pytest.approx(0.25, rel=1e-12)
    assert row["has_next"] is True
    t2 = ("000001", "2023-01-02", 12500.0, 6_000_000_000.0,
          None, 12400.0, 12600.0, 13000.0)
    row2 = ob.make_row(t2)
    assert row2["chg"] is None
    t3 = ("000001", "2023-01-03", 12500.0, 6_000_000_000.0,
          10000.0, None, None, None)
    row3 = ob.make_row(t3)
    assert row3["has_next"] is False
    assert row3["close_d5"] is None
