"""Tests for guarded champion promotion (candidate → champion).

The rule under test: a challenger may only replace the champion when its val AUC
clears an absolute floor AND matches/beats the incumbent. A degenerate model
(val AUC < 0.55) must never be promoted — that failure mode shipped a
near-constant all-DOWN champion in Aug 2026.
"""

import json
import os

import pytest

from app.training.champion_promote import promote
from app.training import champion_promote as cp


def _write_candidate(
    d: str,
    auc: float,
    models: bool = True,
    result_json: bool = True,
    auc_file: "float | None" = None,
) -> str:
    os.makedirs(d, exist_ok=True)
    if models:
        for name in ("xgboost_model.pkl", "lightgbm_model.pkl", "catboost_model.pkl"):
            with open(os.path.join(d, name), "wb") as f:
                f.write(b"stub")
    with open(os.path.join(d, "feature_names.json"), "w") as f:
        json.dump(["return_5d", "volume_ratio_5"], f)
    with open(os.path.join(d, "auc.txt"), "w") as f:
        f.write(f"{(auc if auc_file is None else auc_file):.6f}\n")
    if result_json:
        with open(os.path.join(d, "training-result-20260923-210000.json"), "w") as f:
            json.dump({
                "retrained_at": "2026-09-23T21:00:00",
                "n_rows": 16108,
                "n_features": 173,
                "up_rate": 0.46,
                "model_aucs": {"xgboost": 0.58, "lightgbm": 0.61, "catboost": 0.53},
                "ensemble_auc": auc,
            }, f)
    return d


def _write_champion(d: str, auc: float) -> str:
    os.makedirs(d, exist_ok=True)
    for name in ("xgboost_model.pkl", "lightgbm_model.pkl", "catboost_model.pkl"):
        with open(os.path.join(d, name), "wb") as f:
            f.write(b"incumbent")
    with open(os.path.join(d, "feature_names.json"), "w") as f:
        json.dump(["return_5d"], f)
    with open(os.path.join(d, "auc.txt"), "w") as f:
        f.write(f"{auc:.6f}\n")
    return d


def _write_live_gate(tmp_path, candidate="cand", status="passed", detail="ok"):
    """승격 라이브 스코어 게이트 토큰(champion_promote 가 읽는 형식)."""
    from datetime import datetime
    p = tmp_path / "promote_live_score_gate.json"
    p.write_text(json.dumps({"candidate": candidate, "status": status,
                             "detail": detail, "ts": datetime.now().isoformat()}))
    return p


def test_promotes_better_candidate(tmp_path):
    cand = _write_candidate(str(tmp_path / "cand"), auc=0.62)
    champ = _write_champion(str(tmp_path / "champion"), auc=0.61)

    res = promote(cand, champ, min_auc=0.55)

    assert res["promoted"] is True
    assert res["status"] == "promoted"
    with open(os.path.join(champ, "auc.txt")) as f:
        assert abs(float(f.read().strip()) - 0.62) < 1e-6
    # incumbent preserved for manual revert
    assert res["backup_dir"] and os.path.isdir(res["backup_dir"])
    with open(os.path.join(res["backup_dir"], "auc.txt")) as f:
        assert abs(float(f.read().strip()) - 0.61) < 1e-6


def test_degenerate_candidate_is_rejected(tmp_path):
    """val AUC 0.43 (the Aug 2026 collapse) must not become champion."""
    cand = _write_candidate(str(tmp_path / "cand"), auc=0.4365)
    champ = _write_champion(str(tmp_path / "champion"), auc=0.6131)

    res = promote(cand, champ, min_auc=0.55)

    assert res["promoted"] is False
    assert res["status"] == "kept_incumbent"
    with open(os.path.join(champ, "auc.txt")) as f:
        assert abs(float(f.read().strip()) - 0.6131) < 1e-6


def test_worse_but_above_floor_candidate_is_rejected(tmp_path):
    cand = _write_candidate(str(tmp_path / "cand"), auc=0.58)
    champ = _write_champion(str(tmp_path / "champion"), auc=0.6131)

    res = promote(cand, champ, min_auc=0.55)

    assert res["promoted"] is False
    assert "did not beat incumbent" in res["reason"]


def test_higher_floor_allows_promotion_when_better(tmp_path):
    cand = _write_candidate(str(tmp_path / "cand"), auc=0.645)
    champ = _write_champion(str(tmp_path / "champion"), auc=0.6131)

    res = promote(cand, champ, min_auc=0.60, min_improvement=0.02)

    assert res["promoted"] is True


def test_missing_artifacts_makes_candidate_invalid(tmp_path):
    cand = _write_candidate(str(tmp_path / "cand"), auc=0.70, models=False)
    champ = _write_champion(str(tmp_path / "champion"), auc=0.50)

    res = promote(cand, champ, min_auc=0.55)

    assert res["promoted"] is False
    assert res["status"] == "invalid_candidate"
    assert "xgboost_model.pkl" in res["reason"]


def test_auc_file_mismatch_is_rejected(tmp_path):
    """auc.txt and training-result disagreement means a half-written candidate."""
    cand = _write_candidate(str(tmp_path / "cand"), auc=0.70, auc_file=0.20)
    champ = _write_champion(str(tmp_path / "champion"), auc=0.50)

    res = promote(cand, champ, min_auc=0.55)

    assert res["promoted"] is False
    assert res["status"] == "invalid_candidate"


def test_dry_run_leaves_champion_untouched(tmp_path, monkeypatch):
    cand = _write_candidate(str(tmp_path / "cand"), auc=0.70)
    champ = _write_champion(str(tmp_path / "champion"), auc=0.50)
    monkeypatch.setattr(cp, "LIVE_SCORE_GATE_PATH", str(_write_live_gate(tmp_path)))

    res = promote(cand, champ, min_auc=0.55, dry_run=True)

    assert res["promoted"] is False
    assert res["status"] == "would_promote"
    with open(os.path.join(champ, "auc.txt")) as f:
        assert abs(float(f.read().strip()) - 0.50) < 1e-6


def test_dry_run_reports_would_block_live_score(tmp_path, monkeypatch):
    """dry-run 이 라이브 스코어 게이트를 건너뛰고 would_promote 를 내면 운영자가 오독한다.

    실측(2026-12-02): 후보 champion_cand 는 ensemble_auc 0.5787(기준선 0.5548)·순기대 +0.2043 으로
    would_promote 였지만, 같은 후보의 라이브 토큰은 status=blocked(문턱 0.55 초과 0건, 최대 0.4776)
    이라 실제 실행은 blocked_live_score 로 거부된다. 상태를 분리해 오독을 없앤다.
    """
    cand = _write_candidate(str(tmp_path / "cand"), auc=0.70)
    champ = _write_champion(str(tmp_path / "champion"), auc=0.50)
    gate = _write_live_gate(tmp_path, candidate="cand", status="blocked",
                            detail="후보 신호 0건(문턱 0.55 초과)")
    monkeypatch.setattr(cp, "LIVE_SCORE_GATE_PATH", str(gate))
    monkeypatch.setenv("PROMOTE_LIVE_SCORE_ENFORCE", "1")

    res = cp.promote(cand, champ, min_auc=0.55, dry_run=True)

    assert res["promoted"] is False
    assert res["status"] == "would_block_live_score"
    assert "라이브 스코어 게이트" in res["reason"]
    assert res["live_score_gate"]["ok"] is False
    with open(os.path.join(champ, "auc.txt")) as f:
        assert abs(float(f.read().strip()) - 0.50) < 1e-6


def test_dry_run_missing_live_gate_is_not_a_pass(tmp_path, monkeypatch):
    """게이트 파일이 없으면 실제 실행은 막힌다(코드: ok=False) — dry-run 도 같은 답을 내야 한다."""
    cand = _write_candidate(str(tmp_path / "cand"), auc=0.70)
    champ = _write_champion(str(tmp_path / "champion"), auc=0.50)
    monkeypatch.setattr(cp, "LIVE_SCORE_GATE_PATH", str(tmp_path / "nope.json"))
    monkeypatch.setenv("PROMOTE_LIVE_SCORE_ENFORCE", "1")

    res = cp.promote(cand, champ, min_auc=0.55, dry_run=True)

    assert res["status"] == "would_block_live_score"
