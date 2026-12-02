"""scalp_audit 이 청산가 차이를 '원장 결함'과 '정정 전 슬리피지'로 나누는지.

WHY(2026-12-02 실측): 오늘 청산 5건이 전부 시장가였고 저널가는 주문 시점 호가(트리거)라
브로커 평균매도보다 0.21~0.38% 높았다. 감사는 이를 매 세션 journal_fill_mismatch(고위험)로
올렸지만 15:45 정정 배치가 덮어쓰면 사라지는 값이었다. 반대로 정정 배치가 실패하면 다음 날
행이 창(window)에서 빠져 아무 감사도 남지 않았다 — 잡음은 크고 탐지기는 없던 상태.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from scripts import scalp_audit

KST = timezone(timedelta(hours=9))


def _row(exit_order="market", fallback=None, exit_price=2880.0):
    algo = {}
    if exit_order:
        algo["exit_order"] = exit_order
    if fallback:
        algo["fallback"] = fallback
    return {"code": "203650", "exit_price": exit_price, "algo": algo}


def test_market_exit_before_the_correction_batch_is_measured_not_flagged() -> None:
    verdict = scalp_audit.classify_close_gap(
        _row(), 2869.0, datetime(2026, 12, 2, 12, 5, tzinfo=KST))
    assert verdict is not None
    assert verdict["kind"] == "exit_slippage_pre_sync"
    assert verdict["severity"] == "info"
    assert "-0.38%" in verdict["detail"]


def test_market_exit_after_the_correction_batch_is_a_defect() -> None:
    verdict = scalp_audit.classify_close_gap(
        _row(), 2869.0, datetime(2026, 12, 2, 16, 5, tzinfo=KST))
    assert verdict is not None
    assert verdict["kind"] == "journal_fill_mismatch"
    assert verdict["severity"] == "high"
    assert "정정" in verdict["detail"]


def test_market_fallback_after_a_limit_miss_is_still_a_quote() -> None:
    early = scalp_audit.classify_close_gap(
        _row(exit_order="market", fallback="market_after_limit"), 2869.0,
        datetime(2026, 12, 2, 12, 5, tzinfo=KST))
    assert early["kind"] == "exit_slippage_pre_sync"
    late = scalp_audit.classify_close_gap(
        _row(exit_order="market", fallback="market_after_limit"), 2869.0,
        datetime(2026, 12, 2, 16, 5, tzinfo=KST))
    assert late["kind"] == "journal_fill_mismatch"


def test_limit_exit_is_also_measured_before_the_batch() -> None:
    """지정가 청산도 저널에는 주문가가 적힌다 — 2026-12-02 실측 082270.

    지정가 매도 14,200 으로 4주를 청산했는데 브로커 평균매도는 14,169(-0.22%)였다.
    주문가가 곧 체결가라는 가정이 성립하지 않으므로 정정 전에는 두 유형 모두 측정값이다.
    """
    early = scalp_audit.classify_close_gap(
        _row(exit_order="limit"), 14169.0, datetime(2026, 12, 2, 12, 18, tzinfo=KST))
    assert early["kind"] == "exit_slippage_pre_sync"
    assert early["severity"] == "info"
    late = scalp_audit.classify_close_gap(
        _row(exit_order="limit"), 14169.0, datetime(2026, 12, 2, 16, 5, tzinfo=KST))
    assert late["kind"] == "journal_fill_mismatch"
    assert late["severity"] == "high"


def test_gap_inside_the_tolerance_is_silent() -> None:
    assert scalp_audit.classify_close_gap(_row(), 2874.0,
                                          datetime(2026, 12, 2, 12, 5, tzinfo=KST)) is None
    assert scalp_audit.classify_close_gap(_row(exit_price=0.0), 2869.0,
                                          datetime(2026, 12, 2, 12, 5, tzinfo=KST)) is None


def test_today_closes_carries_algo_and_survives_a_table_without_it() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE trades (id INTEGER PRIMARY KEY, ts TEXT, code TEXT, screener TEXT,"
        " qty INTEGER, price REAL, exit_price REAL, exit_ts TEXT, exit_reason TEXT,"
        " algo_json TEXT)"
    )
    conn.execute(
        "INSERT INTO trades (ts, code, screener, qty, price, exit_price, exit_ts,"
        " exit_reason, algo_json) VALUES (?,?,?,?,?,?,?,?,?)",
        ("2026-12-02T09:10:00+09:00", "203650", "daytrading", 5, 2895.0, 2880.0,
         "2026-12-02T09:14:36+09:00", "tick stop",
         '{"exit_order": "market", "reference_price": 2864.0}'),
    )
    rows = scalp_audit._today_closes(conn, "2026-12-02")
    assert rows[0]["algo"]["exit_order"] == "market"
    assert scalp_audit.price_is_a_quote(rows[0]) is True

    bare = sqlite3.connect(":memory:")
    bare.execute(
        "CREATE TABLE trades (id INTEGER PRIMARY KEY, ts TEXT, code TEXT, screener TEXT,"
        " qty INTEGER, price REAL, exit_price REAL, exit_ts TEXT, exit_reason TEXT)"
    )
    bare.execute(
        "INSERT INTO trades (ts, code, screener, qty, price, exit_price, exit_ts,"
        " exit_reason) VALUES (?,?,?,?,?,?,?,?)",
        ("2026-12-02T09:10:00+09:00", "203650", "daytrading", 5, 2895.0, 2880.0,
         "2026-12-02T09:14:36+09:00", "tick stop"),
    )
    assert scalp_audit._today_closes(bare, "2026-12-02")[0]["algo"] == {}
    assert scalp_audit.price_is_a_quote(scalp_audit._today_closes(bare, "2026-12-02")[0]) is False
