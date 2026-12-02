"""entry_pattern_audit 회귀 테스트 (DB·네트워크 없음).

고정하는 것: 진입 측정 행의 4축 계산(시가 대비·직전 1분 방향·5분 MFE/MAE·보유초),
후보 규칙 3개의 통과 판정, 미체결 행이 규칙 평가에서 빠지는지, Welch t 요약.
2026-12-02 실측 행(엑스게이트 09:10, 아이씨티케이 09:44)을 픽스처로 쓴다.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import entry_pattern_audit as audit


def _entry(**kw):
    base = {
        "id": 1, "ts": "2026-12-02T09:10:24.812982+09:00", "code": "356680", "name": "엑스게이트",
        "qty": 3, "price": 19952.6667, "reference_price": 19790.0, "trigger_price": 19790.0,
        "date": "2026-12-02", "hhmm": 9 * 60 + 10, "exit_ts": "2026-12-02T09:12:04+09:00",
        "exit_price": 19800.0, "exit_reason": "tick stop", "pnl": -565.0, "fees": 107.0,
        "candidate": {"score": 76.1, "edge_score": 4.0},
    }
    base.update(kw)
    return base


OHLC = {
    ("356680", "2026-12-02"): {"open": 20000.0, "prev_close": 19650.0, "close": 19800.0, "source": "naver"},
}
BARS = {
    ("356680", "2026-12-02"): {
        546: 19740.0, 547: 19940.0, 548: 19920.0, 549: 19850.0, 550: 19990.0,
        551: 19830.0, 552: 19880.0,
    },
}


def test_pct_is_none_safe():
    assert round(audit.pct(110, 100), 6) == 10.0
    assert audit.pct(None, 100) is None
    assert audit.pct(110, None) is None
    assert audit.pct(110, 0) is None


def test_build_rows_measures_the_four_axes():
    rows = audit.build_rows([_entry()], OHLC, BARS)
    r = rows[0]
    assert round(r["fill_vs_open"], 3) == round((19952.6667 / 20000.0 - 1) * 100, 3)
    assert r["fill_vs_open"] < 0
    assert r["pre1m_dir"] is False, "09:09(19850) < 09:08(19920) 이므로 직전 1분 방향은 하락"
    assert r["has_minute"] is True
    assert r["hold_sec"] == 99.2
    assert r["filled"] is True
    assert round(r["fill_vs_ref"], 3) == round((19952.6667 / 19790.0 - 1) * 100, 3)


def test_build_rows_without_minutes_stays_undecidable():
    rows = audit.build_rows([_entry(code="089890", date="2026-12-02")], OHLC, {})
    r = rows[0]
    assert r["pre1m_dir"] is None
    assert r["has_minute"] is False
    assert r["open_px"] is None


def test_rule_flags_three_candidates():
    r_ok = {"hhmm": "09:44", "fill_vs_open": 1.24, "pre1m_dir": True}
    assert audit.rule_flags(r_ok) == {
        "r1_fill_ge_open": True, "r2_after_0930": True, "r3_pre1m_up": True}
    r_bad = {"hhmm": "09:10", "fill_vs_open": -0.24, "pre1m_dir": False}
    assert audit.rule_flags(r_bad) == {
        "r1_fill_ge_open": False, "r2_after_0930": False, "r3_pre1m_up": False}
    r_unk = {"hhmm": "09:29", "fill_vs_open": None, "pre1m_dir": None}
    flags = audit.rule_flags(r_unk)
    assert flags["r1_fill_ge_open"] is None and flags["r3_pre1m_up"] is None
    assert flags["r2_after_0930"] is False, "09:29 는 09:30 이전"


def test_evaluate_excludes_unfilled_and_reports_welch():
    rows = [
        {"hhmm": "09:44", "fill_vs_open": 1.2, "pre1m_dir": True, "pnl": 300.0, "filled": True},
        {"hhmm": "09:44", "fill_vs_open": 0.5, "pre1m_dir": True, "pnl": 100.0, "filled": True},
        {"hhmm": "10:30", "fill_vs_open": -1.0, "pre1m_dir": False, "pnl": -200.0, "filled": True},
        {"hhmm": "10:30", "fill_vs_open": -2.0, "pre1m_dir": False, "pnl": -400.0, "filled": True},
        {"hhmm": "11:00", "fill_vs_open": -0.5, "pre1m_dir": None, "pnl": 0.0, "filled": False},
    ]
    out = audit.evaluate(rows, "r1_fill_ge_open")
    assert out["kept"]["n"] == 2 and out["kept"]["net_sum"] == 400.0
    assert out["excluded"]["n"] == 2 and out["excluded"]["net_sum"] == -600.0
    assert out["welch"]["p"] == 0.0, "정규근사 양측 p — 표본 2/2, 평균차 500 → p<0.001"


def test_dist_stats_share_over_stop():
    out = audit.dist_stats([0.2, 0.5, 1.0, 2.0], stop_width=0.75)
    assert out["n"] == 4
    assert out["median"] == 0.75
    assert out["share_over_stop"] == 0.5


def test_summarize_win_rate_and_refs():
    rows = audit.build_rows([_entry()], OHLC, BARS)
    s = audit.summarize(rows)
    assert s["n"] == 1 and s["net_sum"] == -565.0 and s["win_rate"] == 0.0
    assert s["fill_vs_ref_mean"] is not None
