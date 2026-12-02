"""net_expectancy 통계·검정력 순수 함수 회귀 테스트.

WHY (2026-12-02): 매매 검증 계층에 통계 판정이 추가됐다(return_stats/r_stats/power_analysis).
이 수치들은 3분기 판정(rule_protocol)과 필요 표본 환산의 전제이므로, 저널·DB 없이
합성 표본으로 공식(평균/pstdev/SE/CI/t, R-multiple, 검정력 N)을 고정한다.
2026-12-02 실측(저널 전량 n=57, sd 4.6286, 3.0건/일)으로 검정력 표가 스펙 예시
(16,797건(5,599일) · 4,200건(1,400일) · 1,867건(623일))와 일치함도 핀으로 남긴다.
"""
import math
import os
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

import net_expectancy as ne  # noqa: E402


def _row(pnl, qty, price, stop_pct=None, ts="2026-12-01T09:00:00"):
    return {"pnl": pnl, "qty": qty, "entry": price, "stop_pct": stop_pct, "ts": ts}


def test_return_stats_mean_sd_se_t_ci():
    rows = [_row(1000, 10, 10000), _row(-2000, 10, 10000), _row(0, 5, 20000)]
    s = ne.return_stats(rows)
    mean = -1.0 / 3.0
    sd = math.sqrt(14.0 / 9.0)
    se = sd / math.sqrt(3)
    assert s["n"] == 3
    assert s["mean"] == pytest.approx(mean, abs=1e-4)
    assert s["sd"] == pytest.approx(sd, abs=1e-4)
    assert s["se"] == pytest.approx(se, abs=1e-4)
    assert s["t"] == pytest.approx(mean / se, abs=1e-4)
    assert s["ci95_low"] == pytest.approx(mean - 1.96 * se, abs=1e-4)
    assert s["ci95_high"] == pytest.approx(mean + 1.96 * se, abs=1e-4)


def test_return_stats_skips_zero_notional_and_counts_days():
    rows = [
        _row(500, 5, 10000, ts="2026-12-01T09:00:00"),
        _row(-250, 5, 10000, ts="2026-12-02T09:00:00"),
        _row(9999, 0, 10000),
        _row(9999, 5, 0),
    ]
    s = ne.return_stats(rows)
    assert s["n"] == 2
    assert s["mean"] == pytest.approx((1.0 - 0.5) / 2.0, abs=1e-4)
    assert s["trades_per_day"] == 1.0
    assert s["mean_notional"] == pytest.approx(50000.0, abs=1e-4)


def test_return_stats_empty_sample_nulls():
    s = ne.return_stats([])
    assert s["n"] == 0
    assert s["mean"] is None and s["sd"] is None and s["t"] is None
    assert s["ci95_low"] is None and s["trades_per_day"] is None
    r = ne.r_stats([])
    assert r == {"n": 0, "mean": None, "sd": None, "win_rate": None}


def test_r_stats_default_and_explicit_stop_pct():
    rows = [_row(150, 10, 10000, stop_pct=None), _row(-75, 10, 10000, stop_pct=0.01)]
    r = ne.r_stats(rows)
    assert r["n"] == 2
    assert r["mean"] == pytest.approx((0.2 - 0.075) / 2.0, abs=1e-9)
    assert r["win_rate"] == pytest.approx(50.0, abs=1e-9)
    bad = ne.r_stats([_row(150, 10, 10000, stop_pct="")])
    assert bad["mean"] == pytest.approx(0.2, abs=1e-9)


def test_r_stats_win_rate_counts_only_positive():
    rows = [_row(100, 10, 10000, stop_pct=0.01), _row(-100, 10, 10000, stop_pct=0.01),
            _row(0, 10, 10000, stop_pct=0.01), _row(50, 10, 10000, stop_pct=0.01)]
    r = ne.r_stats(rows)
    assert r["win_rate"] == pytest.approx(50.0, abs=1e-9)
    assert r["n"] == 4


def test_power_analysis_ceil_and_real_snapshot():
    p = ne.power_analysis(4.6286, 3.0)
    for target, want_n, want_days in (("0.1", 16797, 5599), ("0.2", 4200, 1400), ("0.3", 1867, 623)):
        assert p[target]["n"] == want_n
        assert p[target]["days"] == want_days
    for target in ("0.1", "0.2", "0.3"):
        n = math.ceil(((1.96 + 0.84) * 4.6286 / float(target)) ** 2)
        assert p[target]["n"] == n
    empty = ne.power_analysis(None, None)
    assert empty["0.1"] == {"n": None, "days": None}
