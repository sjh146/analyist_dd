"""FEED-2 재조준 — 라이브 화면(daytrading)을 검사하고 꺼진 경로는 판정에서 제외한다.

왜 (2026-12-01 리뷰보드 승인): 이전 검사는 swing/close 고정이라 경로가 꺼진 swing 의
확률 문턱(0/20)만 매일 FAIL 로 떴고, 실제 라이브 경로인 daytrading 은 아무도 검사하지
않았다. 이제 ``config_live.json`` 의 screeners·min_edge_score_by_screener 를 읽어 판정한다.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import contract_check as cc  # noqa: E402


def _feed(tmp_path, candidates):
    path = tmp_path / "feed.json"
    path.write_text(json.dumps({"generated_at": "2026-12-02T08:20:00+09:00",
                                "candidates": candidates}), encoding="utf-8")
    return str(path)


def _items(codes_edges, kind="composite"):
    return {"items": [{"stock_code": c, "close_price": "1000", "score": 80.0,
                       "score_kind": kind, "signal_date": "2026-12-01",
                       "edge_score": e} for c, e in codes_edges]}


def test_live_screener_edge_gate_is_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(cc, "FEED", _feed(tmp_path, {
        "daytrading": _items([("000001", 5), ("000002", 4), ("000003", 1)]),
        "swing": _items([("000004", 0)], kind="calibrated_prob"),
    }))
    monkeypatch.setattr(cc, "_load_trader_config", lambda: {
        "screeners": ["daytrading"], "min_edge_score_by_screener": {"daytrading": 4}})
    rep = cc.Report()
    cc.check_consumer_threshold(rep)
    payload = rep.payload()
    assert payload["fails"] == []
    detail = payload["checks"][-1]["detail"]
    assert "엣지≥4 = 2건" in detail
    assert "경로 꺼짐(판정 제외): swing" in detail


def test_live_screener_with_no_passing_candidate_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(cc, "FEED", _feed(tmp_path, {
        "daytrading": _items([("000001", 1), ("000002", 2)])}))
    monkeypatch.setattr(cc, "_load_trader_config", lambda: {
        "screeners": ["daytrading"], "min_edge_score_by_screener": {"daytrading": 4}})
    rep = cc.Report()
    cc.check_consumer_threshold(rep)
    assert rep.payload()["fails"] == ["FEED-2"]


def test_unreadable_config_is_a_failure_not_a_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(cc, "FEED", _feed(tmp_path, {"daytrading": _items([("000001", 9)])}))
    monkeypatch.setattr(cc, "_load_trader_config", lambda: None)
    rep = cc.Report()
    cc.check_consumer_threshold(rep)
    assert rep.payload()["fails"] == ["FEED-2"]
    assert "config_live.json" in rep.payload()["checks"][-1]["detail"]
