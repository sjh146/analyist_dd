"""entry_rule_backtest 순수 함수 DB-free 단위 테스트 (합성 분봉).

커버 대상: 진입 선택(R0/R1/R2/R3/R4), 청산 시뮬(손절/목표/시간),
비용 차감, 통계·판정, kis 우선 중복 제거.
"""
import math
import os
import statistics
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

import entry_rule_backtest as eb


def test_r1_skips_bars_below_open():
    bars = [("0905", 99.0), ("0910", 98.5), ("0911", 98.0), ("0912", 100.5)]
    assert eb.select_entry(bars, "R1", day_open=100.0) == (3, 100.5)


def test_r0_enters_first_bar_after_0910():
    bars = [("0905", 99.0), ("0910", 98.5), ("0911", 98.0)]
    assert eb.select_entry(bars, "R0") == (2, 98.0)


def test_r2_strictly_after_0930():
    bars = [("0929", 100.0), ("0930", 101.0), ("0931", 102.0)]
    assert eb.select_entry(bars, "R2") == (2, 102.0)


def test_r3_first_rising_bar_and_no_prev_guard():
    bars = [("0910", 100.0), ("0911", 99.5), ("0912", 100.2)]
    assert eb.select_entry(bars, "R3") == (2, 100.2)
    headless = [("0911", 100.0), ("0912", 101.0)]
    assert eb.select_entry(headless, "R3") == (1, 101.0)


def test_r4_requires_open_and_rise():
    bars = [("0911", 98.0), ("0912", 100.5)]
    assert eb.select_entry(bars, "R4", day_open=100.0) == (1, 100.5)
    falling = [("0911", 101.0), ("0912", 100.5)]
    assert eb.select_entry(falling, "R4", day_open=100.0) is None
    assert eb.select_entry(bars, "R4", day_open=None) is None


def test_exit_stop_and_target_at_touching_close():
    bars = [("0911", 100.0), ("0912", 100.2), ("0913", 99.2),
            ("0914", 99.5), ("1520", 99.8)]
    assert eb.simulate_exit(bars, 0, 100.0) == (2, 99.2, "stop")
    up = [("0911", 100.0), ("0912", 104.0), ("0913", 105.1)]
    assert eb.simulate_exit(up, 0, 100.0) == (2, 105.1, "target")


def test_exit_time_at_last_bar_le_1520_ignores_later_bars():
    bars = [("0911", 100.0), ("1519", 101.0), ("1520", 101.2),
            ("1521", 95.0), ("1530", 90.0)]
    assert eb.simulate_exit(bars, 0, 100.0) == (2, 101.2, "time")


def test_exit_time_uses_proxy_when_1520_bar_missing():
    bars = [("0911", 100.0), ("1518", 100.5), ("1519", 100.7)]
    assert eb.simulate_exit(bars, 0, 100.0) == (2, 100.7, "time")


def test_trade_return_deducts_round_trip_cost():
    assert abs(eb.trade_return(100.0, 101.0) - 0.0082) < 1e-12
    assert eb.trade_return(100.0, 100.0) == -eb.COST


def test_compute_stats_and_verdict():
    rets = [0.01, -0.02, 0.03]
    s = eb.compute_stats(rets, [10, 20, 30], ["stop", "target", "time"])
    assert s["n"] == 3
    assert abs(s["mean"] - statistics.fmean(rets)) < 1e-12
    assert abs(s["win_rate"] - 2 / 3) < 1e-12
    assert abs(s["hold_mean"] - 20.0) < 1e-12
    assert s["stop_share"] == 1 / 3
    assert abs(s["se"] - statistics.stdev(rets) / math.sqrt(3)) < 1e-12
    assert s["t"] is not None and abs(s["t"]) < 1.0
    assert eb.verdict(s, baseline_mean=0.0) == "기각/유지"
    big_rets = [0.010 + i * 1e-6 for i in range(100)]
    big = eb.compute_stats(big_rets, [5] * 100, ["time"] * 100)
    assert big["t"] is not None and abs(big["t"]) > 100
    assert eb.verdict(big, baseline_mean=0.0) == "채택 후보"
    assert eb.verdict(big, baseline_mean=big["mean"] + 0.01) == "기각/유지"
    assert eb.verdict(eb.compute_stats([], [], []), baseline_mean=0.0) == "기각/유지"


def test_dedupe_prefers_kis_first_row():
    rows = [("A", "2026-11-27", "0911", 100.0, "kis"),
            ("A", "2026-11-27", "0911", 99.9, "naver"),
            ("A", "2026-11-27", "0912", 100.1, "kis")]
    assert list(eb.dedupe_sorted(rows)) == [rows[0], rows[2]]
