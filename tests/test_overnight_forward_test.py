"""overnight_forward_test 순수 함수 계약 — DB 없이 합성 일봉으로 검증한다.

① 유니버스 필터(보통주·종가·거래대금·등락률·예산)와 탈락 사유 집계
② 선별 규칙(거래대금 최대, 동률이면 코드 오름차순) ③ 예산 내 정수 수량
④ net 수익률 비용 반영 ⑤ 정산(시가 없으면 대기 유지) ⑥ 모집단 평균·t
⑦ 판정 3조건(진행중/①③충족/확대) ⑧ 원장 왕복·정산 멱등
"""
import json
import os
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))
import overnight_forward_test as oft  # noqa: E402


def _bar(code, close, tv=8e9, itype="STOCK", open_px=None):
    return {"code": code, "open": open_px if open_px is not None else close, "close": close, "tv": tv, "itype": itype}


def test_select_candidates_applies_every_universe_rule():
    prev = {"A": 1000.0, "B": 1000.0, "C": 1000.0, "D": 1000.0, "E": 1000.0, "F": 60000.0}
    rows = [
        _bar("A", 1050.0),
        _bar("B", 1100.0, itype="ETF"),
        _bar("C", 1100.0, tv=4e9),
        _bar("D", 500.0),
        _bar("E", 1300.0),
        _bar("F", 64000.0),
        _bar("Z", 1100.0),
    ]
    eligible, excluded = oft.select_candidates(rows, prev)

    assert [c["code"] for c in eligible] == ["A"]
    assert excluded["not_stock"] == 1
    assert excluded["tv_lt_min"] == 1
    assert excluded["close_lt_min"] == 1
    assert excluded["chg_above"] == 1
    assert excluded["price_gt_budget"] == 1
    assert excluded["prev_close_missing"] == 1
    assert excluded["chg_below"] == 0


def test_select_candidates_drops_below_gain_threshold_and_at_limit_up():
    prev = {"A": 1000.0, "B": 1000.0, "C": 1000.0}
    rows = [_bar("A", 1035.0), _bar("B", 1034.4), _bar("C", 1250.0)]
    eligible, excluded = oft.select_candidates(rows, prev)
    codes = [c["code"] for c in eligible]

    assert codes == ["A"]
    assert excluded["chg_below"] == 1
    assert excluded["chg_above"] == 1


def test_chg_cap_is_eight_percent_boundary():
    """ASK011 ①: 상한은 +8% — 7.99% 는 적격, 8.00% 는 탈락(경계 포함 여부를 고정한다)."""
    prev = {"A": 1000.0, "B": 1000.0}
    rows = [_bar("A", 1079.9), _bar("B", 1080.0)]
    eligible, excluded = oft.select_candidates(rows, prev)

    assert [c["code"] for c in eligible] == ["A"]
    assert excluded["chg_above"] == 1
    assert oft.CHG_HIGH == 0.08


def test_rank_candidates_keeps_min_chg_over_liquidity():
    """ASK011 ② 기각 계약: 거래대금이 커도 등락률이 크면 뒤로 — 유동성 우선이 아니다."""
    eligible = [
        {"code": "BIG", "close": 5000.0, "tv": 2.0e10, "chg": 0.06},
        {"code": "SML", "close": 5000.0, "tv": 6.0e9, "chg": 0.036},
    ]

    assert [c["code"] for c in oft.rank_candidates(eligible)] == ["SML", "BIG"]


def test_session_breadth_counts_advancers_in_universe():
    """breadth = 유니버스(종가·거래대금·전일종가·상하한±25%) 중 상승 비율 — 기록 전용 필드.

    A(+5%)·E(+10%) 는 분모 포함, B(-1%) 도 종가 1,000 이상이라 분모 포함(하락),
    C 는 거래대금 미달, D(+30%) 는 ±25% 상한 초과로 분모에서 빠진다. E 는 후보 상한(+8%)을
    넘지만 breadth 분모 기준은 ±25% 라서 남는다는 것을 고정한다.
    """
    prev = {"A": 1000.0, "B": 1010.0, "C": 1000.0, "D": 1000.0, "E": 1000.0}
    rows = [
        _bar("A", 1050.0),
        _bar("B", 1000.0),
        _bar("C", 900.0, tv=1e9),
        _bar("D", 1300.0),
        _bar("E", 1100.0),
    ]

    out = oft.session_breadth(rows, prev)
    assert out == {"adv": 2, "tot": 3, "ratio": pytest.approx(2 / 3)}
    assert oft.session_breadth([], {}) == {"adv": 0, "tot": 0, "ratio": None}


def test_build_session_row_records_shadow_k3_in_rank_order():
    prev = {"A": 1000.0, "B": 1000.0, "C": 1000.0, "D": 1000.0}
    rows = [
        _bar("A", 1050.0),
        _bar("B", 1040.0),
        _bar("C", 1036.0),
        _bar("D", 1060.0),
    ]
    row = oft.build_session_row(oft.date(2026, 12, 2), rows, prev)

    assert [p["code"] for p in row["shadow_k3"]] == ["C", "B", "A"]
    assert [p["qty"] for p in row["shadow_k3"]] == [48, 48, 47]
    assert row["pick"]["code"] == "C"
    assert row["breadth"]["tot"] == 4


def test_pick_prefers_lowest_change_then_liquidity_then_code():
    eligible = [
        {"code": "000002", "close": 5000.0, "tv": 9e9, "chg": 0.20},
        {"code": "000004", "close": 5000.0, "tv": 9e9, "chg": 0.041},
        {"code": "000001", "close": 5000.0, "tv": 9e9, "chg": 0.041},
        {"code": "000003", "close": 5000.0, "tv": 8e9, "chg": 0.041},
    ]

    assert oft.pick_sleeve(eligible)["code"] == "000001"
    assert oft.pick_sleeve([]) is None


def test_size_position_floors_to_integer_shares():
    assert oft.size_position(12340.0) == (4, 49360.0)
    assert oft.size_position(50000.0) == (1, 50000.0)
    assert oft.size_position(50001.0) == (0, 0.0)
    assert oft.size_position(0.0) == (0, 0.0)


def test_net_return_applies_round_trip_cost():
    assert oft.net_return(10000.0, 10100.0, 0.0018) == pytest.approx(0.008182, rel=1e-9)
    assert oft.net_return(10000.0, 10000.0, 0.0018) == pytest.approx(-0.0018, rel=1e-9)
    with pytest.raises(ValueError):
        oft.net_return(0.0, 100.0, 0.0018)


def test_settle_row_fills_returns_and_slippage():
    row = {
        "trade_date": "2026-12-02",
        "status": "pending",
        "pick": {"code": "A", "close": 10000.0, "qty": 5, "notional": 50000.0},
        "fill_buy": 10050.0,
        "fill_sell": None,
    }
    out = oft.settle_row(row, oft.date(2026, 12, 3), 10200.0, {"n": 10, "avg": 0.001, "t": 1.0, "win_rate": 0.5})

    assert out["status"] == "settled"
    assert out["settle_price"] == pytest.approx(10200.0)
    assert out["gross_ret"] == pytest.approx(0.02)
    assert out["net_ret"] == pytest.approx(0.018164, rel=1e-6)
    assert out["net_ret_cons"] < out["net_ret"]
    assert out["buy_slippage"] == pytest.approx(0.005)
    assert out["sell_slippage"] is None
    assert out["pnl_krw"] == pytest.approx(908.2, abs=0.5)


def test_settle_row_settles_shadow_k3_with_equal_weight():
    row = {
        "trade_date": "2026-12-02",
        "status": "pending",
        "pick": {"code": "A", "close": 10000.0, "qty": 5, "notional": 50000.0},
        "shadow_k3": [
            {"code": "A", "close": 10000.0, "qty": 5},
            {"code": "B", "close": 5000.0, "qty": 10},
            {"code": "C", "close": 2000.0, "qty": 25},
        ],
        "fill_buy": None,
        "fill_sell": None,
    }
    opens = {"A": 10200.0, "B": 5050.0, "C": 1980.0}
    out = oft.settle_row(row, oft.date(2026, 12, 3), 10200.0, None, opens)

    expected = sum(oft.net_return(row["shadow_k3"][i]["close"], opens[c], oft.COST_SPEC)
                   for i, c in enumerate(("A", "B", "C"))) / 3
    assert out["k3_net_ret"] == pytest.approx(expected)
    assert [s["code"] for s in out["k3_settled"]] == ["A", "B", "C"]
    assert out["k3_net_ret"] < out["net_ret"]


def test_settle_row_without_opens_leaves_shadow_unsettled():
    row = {
        "trade_date": "2026-12-02",
        "status": "pending",
        "pick": {"code": "A", "close": 10000.0, "notional": 50000.0},
        "shadow_k3": [{"code": "A", "close": 10000.0, "qty": 5}],
        "fill_buy": None,
        "fill_sell": None,
    }
    out = oft.settle_row(row, oft.date(2026, 12, 3), 10100.0, None)

    assert out["status"] == "settled"
    assert "k3_net_ret" not in out


def test_settle_row_stays_pending_without_next_open():
    row = {"trade_date": "2026-12-02", "status": "pending", "pick": {"code": "A", "close": 10000.0}, "fill_buy": None, "fill_sell": None}
    out = oft.settle_row(row, oft.date(2026, 12, 3), None, None)

    assert out["status"] == "pending"
    assert "net_ret" not in out


def test_population_stats_mean_and_t():
    cands = [{"code": "A", "close": 1000.0}, {"code": "B", "close": 1000.0}, {"code": "C", "close": 1000.0}]
    settle = [{"code": "A", "open": 1010.0}, {"code": "B", "open": 990.0}, {"code": "C", "open": 1000.0}]
    stats = oft.population_stats(cands, settle)

    expected = sum(oft.net_return(1000.0, px, oft.COST_SPEC) for px in (1010.0, 990.0, 1000.0)) / 3
    assert stats["n"] == 3
    assert stats["avg"] == pytest.approx(expected)
    assert stats["t"] is not None


def test_population_stats_skips_missing_codes():
    stats = oft.population_stats([{"code": "A", "close": 1000.0}], [{"code": "B", "open": 1010.0}])
    assert stats == {"n": 0, "avg": None, "sd": None, "t": None, "win_rate": None}


def _settled_rows(count, net, slip=None, fatal_at=None):
    rows = []
    for index in range(count):
        value = oft.FATAL_LOSS - 0.01 if fatal_at == index else net
        rows.append(
            {
                "trade_date": f"2026-12-{index + 1:02d}",
                "status": "settled",
                "net_ret": value,
                "net_ret_cons": value - 0.0003,
                "gross_ret": value + 0.0018,
                "pnl_krw": value * 50000.0,
                "sell_slippage": slip,
                "population": {"n": 10, "avg": 0.0008, "sd": 0.02, "t": 2.0, "win_rate": 0.5},
            }
        )
    return rows


def test_summarize_reports_shadow_k3_series():
    rows = _settled_rows(4, 0.004)
    for i, row in enumerate(rows):
        row["k3_net_ret"] = 0.002 if i < 3 else -0.001
    summary = oft.summarize(rows)

    assert summary["shadow_k3"]["sessions"] == 4
    assert summary["shadow_k3"]["avg_net_ret"] == pytest.approx((0.002 * 3 - 0.001) / 4)
    assert summary["shadow_k3"]["cum_return"] == pytest.approx(1.002 ** 3 * 0.999 - 1.0, rel=1e-9)
    assert oft.summarize([])["shadow_k3"]["sessions"] == 0


def test_summarize_reports_progress_before_target():
    summary = oft.summarize(_settled_rows(5, 0.004))
    assert summary["sessions_settled"] == 5
    assert summary["verdict"] == "진행중 5/20 세션"
    assert summary["criteria"]["c1_avg"] is True
    assert summary["criteria"]["c2_slippage"] is None


def test_summarize_passes_1_and_3_but_flags_slippage_unmeasured():
    summary = oft.summarize(_settled_rows(20, 0.001))
    assert summary["verdict"] == "①③ 충족 · ② 미측정 — 실주문 체결가 필요"
    assert summary["population"]["trades"] == 200
    assert summary["population"]["avg_net_ret"] == pytest.approx(0.0008)
    assert summary["population"]["t"] == pytest.approx(0.0008 / (0.02 / 200 ** 0.5), rel=1e-6)


def test_summarize_approves_only_with_all_three_criteria():
    summary = oft.summarize(_settled_rows(20, 0.001, slip=0.0004))
    assert summary["verdict"] == "확대 검토(①②③ 충족)"


def test_summarize_rejects_when_average_below_half_of_model():
    summary = oft.summarize(_settled_rows(20, 0.0003, slip=0.0004))
    assert summary["criteria"]["c1_avg"] is False
    assert summary["verdict"] == "기각/보류 — 미달 조건 있음"


def test_summarize_rejects_on_fatal_loss():
    summary = oft.summarize(_settled_rows(20, 0.002, slip=0.0004, fatal_at=7))
    assert summary["fatal_losses"] == 1
    assert summary["criteria"]["c3_no_fatal"] is False
    assert summary["verdict"] == "기각/보류 — 미달 조건 있음"


def test_build_session_row_records_no_candidate_and_exclusions():
    rows = [_bar("A", 1100.0, tv=1e9)]
    row = oft.build_session_row(oft.date(2026, 12, 2), rows, {"A": 1000.0})
    assert row["status"] == "no_candidate"
    assert row["pick"] is None
    assert row["excluded"]["tv_lt_min"] == 1


def test_ledger_roundtrip_is_stable_and_keeps_one_row_per_date(tmp_path):
    path = str(tmp_path / "ledger.jsonl")
    ledger = {
        "2026-12-03": {"trade_date": "2026-12-03", "status": "pending", "pick": None},
        "2026-12-02": {"trade_date": "2026-12-02", "status": "no_candidate", "pick": None},
    }
    oft.write_ledger(path, ledger)
    first = open(path, encoding="utf-8").read()
    oft.write_ledger(path, oft.read_ledger(path))
    second = open(path, encoding="utf-8").read()

    assert first == second
    assert [json.loads(line)["trade_date"] for line in first.strip().splitlines()] == ["2026-12-02", "2026-12-03"]


def test_read_ledger_skips_broken_line(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_text('{"trade_date": "2026-12-02", "status": "pending"}\nnot-json\n', encoding="utf-8")
    ledger = oft.read_ledger(str(path))

    assert list(ledger) == ["2026-12-02"]


def test_default_start_never_backfills_before_window_start(monkeypatch, tmp_path):
    start_file = tmp_path / "window_start.txt"
    start_file.write_text("2026-12-02\n", encoding="utf-8")
    monkeypatch.setattr(oft, "WINDOW_START_FILE", str(start_file))
    ledger_path = str(tmp_path / "ledger.jsonl")

    assert oft.window_start() == oft.date(2026, 12, 2)
    assert oft.default_start(oft.date(2026, 12, 10), ledger_path) == oft.date(2026, 12, 3)
    assert oft.default_start(oft.date(2026, 12, 4), ledger_path) == oft.date(2026, 12, 2)


def test_default_start_continues_after_last_ledger_row(monkeypatch, tmp_path):
    start_file = tmp_path / "window_start.txt"
    start_file.write_text("2026-12-02\n", encoding="utf-8")
    monkeypatch.setattr(oft, "WINDOW_START_FILE", str(start_file))
    ledger_path = str(tmp_path / "ledger.jsonl")
    oft.write_ledger(ledger_path, {"2026-12-04": {"trade_date": "2026-12-04", "status": "settled"}})

    assert oft.default_start(oft.date(2026, 12, 10), ledger_path) == oft.date(2026, 12, 5)


def test_window_start_missing_file_is_none(monkeypatch, tmp_path):
    monkeypatch.setattr(oft, "WINDOW_START_FILE", str(tmp_path / "absent.txt"))
    assert oft.window_start() is None
