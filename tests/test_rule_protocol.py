"""rule_protocol 저장·판정 회귀 테스트.

WHY (2026-12-02): 규칙 단위 3분기 판정(insufficient/accept/reject)이 매매 검증 계층에
들어간다. 저장소 경로를 tmp_path 로 주입해 저널·DB 없이, ①중복 등록 거부 ②3분기 판정
③멱등 갱신(재판정 시 항목 수 불변) ④net_per_trade → ret% 환산을 고정한다.
"""
import json
import os
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

import rule_protocol as rp  # noqa: E402


def _evidence(n=120, ret_pct=0.5):
    return {
        "n": n,
        "net_per_trade": 250.0,
        "mean_notional": 50000.0,
        "ret_pct": ret_pct,
        "sd": 4.63,
        "t": 1.2,
        "ci95_low": -0.5,
        "ci95_high": 1.5,
        "sample_since": "2026-11-28",
    }


def test_register_writes_item_and_rejects_duplicate(tmp_path):
    store = tmp_path / "rules.json"
    item = rp.register(str(store), "R001", "가설 A", "net_per_trade", 0.2, 100)
    assert item["status"] == "registered" and item["evidence"] is None
    assert item["registered_at"]
    loaded = rp.load_store(str(store))
    assert len(loaded["items"]) == 1 and loaded["items"][0]["id"] == "R001"
    with pytest.raises(ValueError):
        rp.register(str(store), "R001", "가설 B", "net_per_trade", 0.3, 50)
    assert len(rp.load_store(str(store))["items"]) == 1


def test_register_validates_inputs_and_missing_store(tmp_path):
    store = tmp_path / "sub" / "rules.json"
    item = rp.register(str(store), "R001", "가설", "net_per_trade", 0.2, 100)
    assert item["id"] == "R001"
    assert rp.load_store(str(store))["items"][0]["hypothesis"] == "가설"
    with pytest.raises(ValueError):
        rp.register(str(store), "R002", "가설", "other_metric", 0.2, 100)
    with pytest.raises(ValueError):
        rp.register(str(store), "R002", "가설", "net_per_trade", 0.0, 100)
    with pytest.raises(ValueError):
        rp.register(str(store), "R002", "가설", "net_per_trade", 0.2, 0)


def test_judge_item_three_verdicts(tmp_path):
    store = tmp_path / "rules.json"
    rp.register(str(store), "R001", "가설", "net_per_trade", 0.2, 100)
    item = rp.load_store(str(store))["items"][0]
    assert rp.judge_item(item, _evidence(n=30, ret_pct=5.0)) == "insufficient"
    assert rp.judge_item(item, _evidence(n=120, ret_pct=0.3)) == "accept"
    assert rp.judge_item(item, _evidence(n=120, ret_pct=-0.1)) == "reject"
    assert rp.judge_item(item, _evidence(n=120, ret_pct=0.2)) == "reject"


def test_judge_updates_item_and_rerun_is_idempotent(tmp_path):
    store = tmp_path / "rules.json"
    rp.register(str(store), "R001", "가설", "net_per_trade", 0.2, 100)
    item = rp.judge(str(store), "R001", _evidence(n=30, ret_pct=5.0))
    assert item["status"] == "insufficient"
    assert item["decided_at"] is not None and item["evidence"]["n"] == 30
    assert len(rp.load_store(str(store))["items"]) == 1
    item2 = rp.judge(str(store), "R001", _evidence(n=120, ret_pct=0.3))
    assert item2["status"] == "accept" and item2["evidence"]["n"] == 120
    items = rp.load_store(str(store))["items"]
    assert len(items) == 1 and items[0]["status"] == "accept"
    with pytest.raises(ValueError):
        rp.judge(str(store), "R999", _evidence())


def test_evidence_from_report_converts_net_per_trade_to_ret_pct():
    report = {
        "since": "2026-11-28",
        "total": {"net_per_trade": 100.0},
        "return_stats": {"n": 12, "mean_notional": 50000.0, "sd": 1.6,
                         "t": -1.0, "ci95_low": -1.2, "ci95_high": 0.1},
    }
    ev = rp.evidence_from_report(report)
    assert ev["ret_pct"] == pytest.approx(0.2, abs=1e-9)
    assert ev["n"] == 12 and ev["sample_since"] == "2026-11-28"
    assert ev["net_per_trade"] == 100.0
    with pytest.raises(ValueError):
        rp.evidence_from_report({"total": {}})
    with pytest.raises(ValueError):
        rp.evidence_from_report({"total": {"net_per_trade": 1.0},
                                 "return_stats": {"n": 0, "mean_notional": 1.0}})


def test_store_roundtrip_json_shape(tmp_path):
    store = tmp_path / "rules.json"
    rp.register(str(store), "R001", "가설", "net_per_trade", 0.2, 100)
    with open(store, encoding="utf-8") as f:
        raw = json.load(f)
    assert set(raw.keys()) == {"items"}
    keys = {"id", "hypothesis", "metric", "target", "min_n", "registered_at",
            "status", "decided_at", "evidence"}
    assert set(raw["items"][0].keys()) == keys
