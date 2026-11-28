"""자본 제약 시뮬레이터 단위검증 — sim_session 의 정수주 배정·미매수·비용 계산.

실행: python3 scripts/_capital_topk_sim_test.py
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from capital_topk_sim import sim_session  # noqa: E402

FEES = (0.0005, 0.0005, 0.002)


def row(px, exit_px):
    """진입가·청산가만 가진 enrich 행 모형(다른 필드는 sim_session 이 쓰지 않는다)."""
    return {"entry_px": px, "exit_px": exit_px, "gross_pct": (exit_px / px - 1) * 100}


def test_integer_shares_and_cash_drag():
    """자본 10,000·슬롯 10,000 에 주가 3,000 이면 3주만 사고 잔여 1,000 은 현금(투입 0.9)."""
    s = sim_session([row(3000.0, 3300.0)], 10000.0, 1, FEES)
    cost = 3 * 3000.0
    gross = 3 * 3300.0
    net = gross - cost - cost * 0.0005 - gross * (0.0005 + 0.002)
    assert abs(s["ret_pct"] - net / 10000.0 * 100.0) < 1e-9, s
    assert s["filled"] == 1 and s["unaffordable"] == 0
    assert abs(s["deployed_frac"] - 0.9) < 1e-9


def test_unaffordable_slot_is_cash():
    """슬롯 10,000 < 주가 12,000 이면 0주 — 수익 0, 현금 유지, 미매수로 집계."""
    s = sim_session([row(12000.0, 13200.0)], 10000.0, 1, FEES)
    assert s["filled"] == 0 and s["unaffordable"] == 1
    assert abs(s["ret_pct"]) < 1e-12
    assert s["min_unaffordable_px"] == 12000.0


def test_equal_weight_when_all_affordable():
    """큰 자본에서는 분수주 동일비중(+1%/−1% 평균 0 − 왕복 0.30%p)으로 수렴한다."""
    picks = [row(1000.0, 1010.0), row(1000.0, 990.0)]
    s = sim_session(picks, 1e12, 2, FEES)
    rt = sum(FEES) * 100.0
    frac = (1.0 + -1.0) / 2 - rt
    assert abs(s["ret_pct"] - frac) < 1e-4, (s["ret_pct"], frac)


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("PASS", name)
    print(f"{n}/{n} PASS")
