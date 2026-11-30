#!/usr/bin/env python3
"""_judge_baseline_arm_test.py — CG612: `baseline_arm` 등록 키가 판정기를 살리는지 검증.

왜: CG610 런(2026-12-01T02:32:53)은 arm 2개가 모두 측정됐는데도 verdict='기준선없음' 으로 기록됐다.
판정기가 대조군을 (a) `paired_reference` (b) `counterfactual` 첫 토큰 순으로만 찾고, 이름이 고정
목록(LS_quant_q30_h5 등)에 없으면 후보 arm 이 없다고 판단했기 때문이다. `baseline_arm` 키를
받아들이되, 없을 때의 기존 동작('기준선없음')은 그대로 보존해야 한다.

실행: python3 scripts/_judge_baseline_arm_test.py
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))

import model_engineer_cycle as M


def _summary(path, deltas):
    base = [0.5500, 0.5480, 0.5530, 0.5490, 0.5510]
    cand = [round(b + d, 4) for b, d in zip(base, deltas)]
    res = []
    for exp, vals in (("CG610_bin_h5", base), ("CG611_q20_h5", cand)):
        res.append({"exp": exp, "desc": exp, "n_rows_used": 100,
                    "n_effective_features": [30],
                    "folds": {f"fold{i}": {"mean": v, "train_rows": 10, "test_rows": 5}
                              for i, v in enumerate(vals)}})
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"finished_at": "2026-12-01T03:00:00+09:00", "results": res}, f)
    return path


def main():
    fails = []
    tmp = tempfile.mkdtemp()
    p = _summary(os.path.join(tmp, "wf.json"), [0.025, 0.021, 0.019, 0.024, 0.022])

    it = {"id": "T1", "baseline_arm": "CG610_bin_h5", "arm_list": ["CG611_q20_h5"],
          "counterfactual": "핵심모델 점수 그대로의 top-k", "metric": "baseline_protocol_gap"}
    parsed = M.parse_baseline_protocol_gap(p, 0.0, item=it)
    ok_ref = parsed.get("paired_reference") == "CG610_bin_h5"
    print(f"  [{'PASS' if ok_ref else 'FAIL'}] baseline_arm 이 짝 기준으로 채택 — {parsed.get('paired_reference')}")
    if not ok_ref:
        fails.append("baseline_arm 채택")
    pair = (parsed.get("pairs") or {}).get("CG611_q20_h5") or {}
    ok_pair = abs(float(pair.get("mean", 0)) - 0.0222) < 0.002 and pair.get("pos") == 5
    print(f"  [{'PASS' if ok_pair else 'FAIL'}] 짝 Δ 계산 — {pair.get('mean')} (양 {pair.get('pos')}/{pair.get('n')})")
    if not ok_pair:
        fails.append("짝 Δ")
    verdict, detail, delta = M.judge_baseline_protocol_gap(it, parsed)
    ok_judge = verdict == "신호있음"
    print(f"  [{'PASS' if ok_judge else 'FAIL'}] 판정=신호있음 — {verdict} · Δ {delta}")
    if not ok_judge:
        fails.append("판정 신호있음")

    it2 = {"id": "T2", "counterfactual": "핵심모델 점수 그대로의 top-k",
           "metric": "baseline_protocol_gap"}
    parsed2 = M.parse_baseline_protocol_gap(p, 0.0, item=it2)
    verdict2, _, _ = M.judge_baseline_protocol_gap(it2, parsed2)
    ok_old = verdict2 == "기준선없음"
    print(f"  [{'PASS' if ok_old else 'FAIL'}] 기존 동작 보존(arm_list·baseline_arm 없음) — {verdict2}")
    if not ok_old:
        fails.append("기존 동작 보존")

    it2b = {"id": "T2b", "arm_list": ["CG611_q20_h5"],
            "counterfactual": "핵심모델 점수 그대로의 top-k", "metric": "baseline_protocol_gap"}
    parsed2b = M.parse_baseline_protocol_gap(p, 0.0, item=it2b)
    verdict2b, _, _ = M.judge_baseline_protocol_gap(it2b, parsed2b)
    ok_old2 = verdict2b == "판정불가"
    print(f"  [{'PASS' if ok_old2 else 'FAIL'}] 기존 동작 보존(arm_list 있고 짝 없음 → 판정불가) — {verdict2b}")
    if not ok_old2:
        fails.append("기존 동작 보존2")

    it3 = {"id": "T3", "arm": "CG611_q20_h5", "baseline_arm": "CG610_bin_h5",
           "command": "python scripts/wf_label_sweep.py --only CG610_bin_h5,CG611_q20_h5"}
    w3 = M.prereg_control_gap(it3)
    ok_pg = w3 is None
    print(f"  [{'PASS' if ok_pg else 'FAIL'}] 등록 경고 없음(baseline_arm 이 --only 에 있음) — {w3}")
    if not ok_pg:
        fails.append("등록 경고")

    it4 = {"id": "T4", "arm": "CG611_q20_h5",
           "command": "python scripts/wf_label_sweep.py --only CG611_q20_h5"}
    w4 = M.prereg_control_gap(it4)
    ok_pg4 = isinstance(w4, str) and "판정불가" not in w4
    print(f"  [{'PASS' if ok_pg4 else 'FAIL'}] 대조군 없는 등록은 여전히 경고 — {str(w4)[:70]}")
    if not ok_pg4:
        fails.append("경고 보존")

    print(f"\n{'ALL PASS' if not fails else 'FAIL: ' + ', '.join(fails)} ({len(fails)} fail)")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
