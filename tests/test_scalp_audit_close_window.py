"""scalp_audit 의 청산 대조가 청산일 기준으로 행을 고르는지.

WHY(2026-12-01 실측): 정정 도구(trader_core/journal_sync.py)는 2026-11-30 에 행 선택을
진입일에서 청산일로 바꿨다 — 이월 포지션의 청산이 영원히 정정 대상에서 빠졌기 때문이다.
감사의 journal_fill_mismatch 는 여전히 _today_entries(진입일 기준)를 돌고 있어서, 전일 이월
포지션을 오늘 판 경우 그 청산은 어떤 감사에도 잡히지 않았다(저널 52행 중 11행이 진입일과
청산일이 다르다). 검사 창을 정정 도구와 같은 청산일 기준으로 맞춘다.
"""
from __future__ import annotations

import sqlite3

from scripts import scalp_audit


def _journal(rows):
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE trades (id INTEGER PRIMARY KEY, ts TEXT, code TEXT, screener TEXT,"
        " qty REAL, price REAL, exit_price REAL, exit_ts TEXT, exit_reason TEXT)"
    )
    conn.executemany(
        "INSERT INTO trades (ts, code, screener, qty, price, exit_price, exit_ts,"
        " exit_reason) VALUES (?,?,?,?,?,?,?,NULL)",
        rows,
    )
    return conn


def test_carried_close_is_in_the_window() -> None:
    conn = _journal([
        ("2026-11-30T14:50:00.000000+09:00", "005930", "daytrading", 3, 10000.0, 9700.0,
         "2026-12-01T09:12:00.000000+09:00"),
    ])
    closes = scalp_audit._today_closes(conn, "2026-12-01")
    assert [r["code"] for r in closes] == ["005930"]
    assert closes[0]["exit_price"] == 9700.0


def test_same_day_close_is_in_the_window() -> None:
    conn = _journal([
        ("2026-12-01T09:10:00.000000+09:00", "000660", "daytrading", 1, 5000.0, 5200.0,
         "2026-12-01T10:07:00.000000+09:00"),
    ])
    assert [r["code"] for r in scalp_audit._today_closes(conn, "2026-12-01")] == ["000660"]


def test_previous_day_close_and_open_rows_are_outside_the_window() -> None:
    conn = _journal([
        ("2026-11-28T09:10:00.000000+09:00", "035720", "daytrading", 1, 4000.0, 4100.0,
         "2026-11-28T11:00:00.000000+09:00"),
        ("2026-12-01T09:10:00.000000+09:00", "068270", "daytrading", 2, 30000.0, None, None),
    ])
    assert scalp_audit._today_closes(conn, "2026-12-01") == []


def test_boundary_is_midnight_kst_not_midday() -> None:
    conn = _journal([
        ("2026-11-30T09:00:00.000000+09:00", "051910", "daytrading", 1, 1000.0, 1010.0,
         "2026-12-01T00:00:01.000000+09:00"),
        ("2026-11-30T09:00:00.000000+09:00", "005380", "daytrading", 1, 1000.0, 1010.0,
         "2026-12-01T23:59:59.000000+09:00"),
        ("2026-11-30T09:00:00.000000+09:00", "000270", "daytrading", 1, 1000.0, 1010.0,
         "2026-12-02T00:00:00.000000+09:00"),
    ])
    codes = [r["code"] for r in scalp_audit._today_closes(conn, "2026-12-01")]
    assert codes == ["051910", "005380"]


def test_cancelled_unfilled_row_is_not_a_close() -> None:
    conn = _journal([
        ("2026-12-01T11:04:00.000000+09:00", "050890", "daytrading", 1, 10040.0, 10040.0,
         "2026-12-01T11:05:00.000000+09:00"),
    ])
    conn.execute(
        "UPDATE trades SET exit_reason = 'entry order cancelled unfilled (68s)' WHERE code = ?",
        ("050890",),
    )
    row = scalp_audit._today_closes(conn, "2026-12-01")[0]
    assert "cancelled unfilled" in row["exit_reason"]
