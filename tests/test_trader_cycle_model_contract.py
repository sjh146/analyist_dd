"""trader_cycle 계약2 검증 소스 — 성적표 JSON 우선, 원장 문자열은 폴백.

WHY (2026-12-02 09:25 실측): `verify_model_handoff` 가 원장 **최근 5행**만 문자열 grep 해서
`validation` 블록이 없는 기록(CG631·CG634·CG637 — 다른 경로로 append)이 창을 차지한 날
성적표가 멀쩡한데도 gaps 5개(folds·mean_std·fold_win_rate·purge·promote_dryrun)로 오탐했다.
계약 2번의 산출물은 원장이 아니라 검증 성적표이므로, 성적표가 있으면 그 필드로 판정하고
원장 검사는 폴백으로만 쓴다. 승격 dry-run 은 '존재'와 '완결성'을 분리해 미완을 계속 드러낸다.
"""
import importlib.util
import json
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_cycle():
    path = os.path.join(_REPO, "scripts", "trader_cycle.py")
    spec = importlib.util.spec_from_file_location("trader_cycle_model_contract_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


SCORECARD = {
    "generated_at": "2026-12-02T06:07:04",
    "fold_stats": {"folds": [0.5241, 0.5096], "mean": 0.5169, "std": 0.0072,
                   "fold_win_rate": 1.0, "n_folds": 2},
    "purge": {"policy": "라벨 참조일 기준 h거래일 purge", "horizon": 5},
    "promote_dryrun": {"status": "kept_incumbent", "complete": False,
                       "missing": ["reason", "champion_baseline"]},
}


def test_scorecard_wins_even_when_ledger_rows_lack_validation(tmp_path, monkeypatch):
    tc = _load_cycle()
    monkeypatch.setattr(tc, "PROJ", str(tmp_path))
    _write(tmp_path / "data/reports/model_engineer_scorecard.json", SCORECARD)
    # 최근 5행에 folds/purge/dry-run 문자열이 전혀 없는 원장(실제 CG631·CG634·CG637 형태)
    with open(tmp_path / "data/reports/model_engineer_ledger.jsonl", "w", encoding="utf-8") as f:
        for i in range(5):
            f.write(json.dumps({"ts": f"2026-12-02T0{i}:00:00+09:00", "id": f"CG{630+i}",
                                "verdict": "측정", "detail": "원장 기록"}) + "\n")
    out = tc.verify_model_handoff()
    assert out["source"] == "scorecard"
    assert out["gaps"] == []
    assert out["promote_dryrun_complete"] is False
    assert out["promote_dryrun_missing"] == ["reason", "champion_baseline"]


def test_ledger_text_fallback_when_scorecard_missing(tmp_path, monkeypatch):
    tc = _load_cycle()
    monkeypatch.setattr(tc, "PROJ", str(tmp_path))
    os.makedirs(tmp_path / "data/reports", exist_ok=True)
    with open(tmp_path / "data/reports/model_engineer_ledger.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "CG1", "validation": {
            "fold_stats": {"folds": [0.5, 0.52], "mean": 0.51, "std": 0.01, "fold_win_rate": 1.0},
            "purge": {"policy": "h5"}, "promote_dryrun": {"status": "kept_incumbent"}}},
            ensure_ascii=False) + "\n")
    out = tc.verify_model_handoff()
    assert out["source"] == "ledger"
    assert out["gaps"] == []


def test_missing_scorecard_field_is_still_reported(tmp_path, monkeypatch):
    tc = _load_cycle()
    monkeypatch.setattr(tc, "PROJ", str(tmp_path))
    sc = json.loads(json.dumps(SCORECARD))
    sc.pop("purge")
    _write(tmp_path / "data/reports/model_engineer_scorecard.json", sc)
    out = tc.verify_model_handoff()
    assert out["gaps"] == ["purge"]
