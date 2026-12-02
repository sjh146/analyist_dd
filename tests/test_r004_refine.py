"""r004_refine 순수 함수 DB-free 단위 테스트 (합성 후보, DB 접속 없음).

계약: ① K 선별(후보 부족·동률·0건·K<=0) ② 동일가중 일수익률(현금일 0)
③ Sharpe·최대낙폭·연율(기하)·일승률 계산 ④ breadth 3분위 동수 분할(소표본 포함)
⑤ (A)(B) 구간 경계 lo<=x<hi ⑥ 우위 구간 판정 임계값(t>=1.96 & 평균>=전체+0.05%p).
"""
import math
import os
import statistics
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))
import r004_refine as rr  # noqa: E402


def _cand(code, chg, s1, tv=8e9):
    return {"stock_code": code, "chg": chg, "tv": tv, "s1": s1}


def test_pick_k_insufficient_candidates_takes_all():
    cands = [_cand("A", 0.05, 0.01), _cand("B", 0.04, 0.02)]
    picked = rr.pick_k(cands, 3, "minDayChg")
    assert [c["stock_code"] for c in picked] == ["B", "A"]
    picked = rr.pick_k(cands, 1, "minDayChg")
    assert [c["stock_code"] for c in picked] == ["B"]
    assert rr.pick_k([], 3, "minDayChg") == []
    assert rr.pick_k(cands, 0, "minDayChg") == []


def test_pick_k_selector_orders_and_tie_break():
    cands = [_cand("C", 0.06, 0.03), _cand("A", 0.04, 0.01), _cand("B", 0.04, 0.02)]
    picked = rr.pick_k(cands, 2, "maxDayChg")
    assert [c["stock_code"] for c in picked] == ["C", "A"]
    picked = rr.pick_k(cands, 2, "minDayChg")
    assert [c["stock_code"] for c in picked] == ["A", "B"]
    with pytest.raises(ValueError):
        rr.pick_k(cands, 1, "nope")


def test_daily_return_equal_weight_and_cash_day():
    picked = [_cand("A", 0.04, 0.010), _cand("B", 0.05, 0.020), _cand("C", 0.06, -0.015)]
    assert rr.daily_return(picked) == pytest.approx((0.010 + 0.020 - 0.015) / 3, rel=1e-12)
    assert rr.daily_return([]) == 0.0


def test_sim_metrics_sharpe_maxdd_annual_and_win_rate():
    rets = [0.01, -0.005, 0.02, -0.03]
    m = rr.sim_metrics(rets, trading_days=4)
    assert m["days"] == 4
    assert m["trading_days"] == 4
    assert m["cash_days"] == 0
    mean = statistics.fmean(rets)
    sd = statistics.stdev(rets)
    assert m["sharpe"] == pytest.approx(mean / sd * math.sqrt(250), rel=1e-12)
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    for r in rets:
        equity *= 1.0 + r
        peak = max(peak, equity)
        max_dd = min(max_dd, equity / peak - 1.0)
    assert m["max_dd"] == pytest.approx(max_dd, rel=1e-12)
    assert m["annual_return_geom"] == pytest.approx(equity ** (250.0 / 4) - 1.0, rel=1e-12)
    assert m["total_return"] == pytest.approx(equity - 1.0, rel=1e-12)
    assert m["win_rate"] == pytest.approx(2 / 4, rel=1e-12)


def test_sim_metrics_cash_days_denominator_and_degenerate():
    rets = [0.01, 0.0, -0.01, 0.0]
    m = rr.sim_metrics(rets, trading_days=2)
    assert m["cash_days"] == 2
    assert m["win_rate"] == pytest.approx(1 / 2, rel=1e-12)
    assert rr.sim_metrics([0.01, 0.01], 2)["sharpe"] is None
    m0 = rr.sim_metrics([], 0)
    assert m0["sharpe"] is None
    assert m0["annual_return_geom"] is None
    assert m0["max_dd"] is None
    assert m0["win_rate"] is None


def test_assign_terciles_splits_evenly_and_handles_tiny_n():
    vals = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
    q = rr.assign_terciles(vals)
    assert sorted(q) == [0, 0, 0, 1, 1, 1, 2, 2, 2]
    assert [vals[i] for i, x in enumerate(q) if x == 0] == [0.1, 0.2, 0.3]
    assert [vals[i] for i, x in enumerate(q) if x == 2] == [0.7, 0.8, 0.9]
    assert rr.assign_terciles([0.5, 0.4]) == [1, 0]
    assert rr.assign_terciles([0.7]) == [0]
    assert rr.assign_terciles([]) == []


def test_bucket_stats_boundaries_lo_inclusive_hi_exclusive():
    cands = [_cand("A", 0.04, 0.002), _cand("B", 0.0499, 0.002),
             _cand("C", 0.05, 0.002), _cand("D", 0.12, 0.002)]
    rows = rr.bucket_stats(cands, rr.CHG_BUCKETS, lambda c: c["chg"])
    assert [r["stats"]["n"] for r in rows] == [2, 1, 0, 1]
    assert [r["label"] for r in rows] == ["3.45~5%", "5~8%", "8~12%", "12~25%"]
    assert rows[3]["stats"]["mean"] == pytest.approx(0.002, rel=1e-12)
    tv_rows = rr.bucket_stats(
        [_cand("A", 0.04, 0.002, tv=5e9), _cand("B", 0.04, 0.002, tv=1e10),
         _cand("C", 0.04, 0.002, tv=3e10)],
        rr.TV_BUCKETS, lambda c: c["tv"])
    assert [r["stats"]["n"] for r in tv_rows] == [1, 1, 1]


def test_superior_verdict_thresholds():
    stats = {"n": 100, "mean": 0.0015, "sd": 0.005, "t": 3.0,
             "ci_lo": 0.0005, "ci_hi": 0.0025, "win_rate": 0.5}
    assert rr.superior_verdict(stats, 0.001)[0] is True
    assert rr.superior_verdict(stats, 0.0012)[0] is False
    assert rr.superior_verdict({**stats, "t": 1.5}, 0.001)[0] is False
    assert rr.superior_verdict({**stats, "mean": 0.00149}, 0.001)[0] is False
    assert rr.superior_verdict({"n": 0, "mean": None, "t": None}, 0.001)[0] is False
