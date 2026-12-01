#!/usr/bin/env python3
"""_cg463_pair_t_test.py — 구동기 폴드 짝 t 병기 자체점검 (CG463).

배선 대상: scripts/model_engineer_cycle.py
  ① parse_baseline_protocol_gap — pairs[arm] 에 se·t 를 만든다
  ② judge_baseline_protocol_gap  — 판정 detail 에 '짝 t' 를 병기한다

왜 이 검사가 필요한가(실측 CG462, 2026-11-24): 같은 런 폴드 짝 Δ SE 중앙 0.0050 인데
p75 0.0129 · max 0.0185 로 런마다 4배 차이가 난다. 단일 문턱(+0.02)만 쓰면 고잡음 런의
우연한 |Δ|≥0.02 를 '신호'로 읽는다. 이번 변경은 **병기만** 하므로(문턱 불변) 회귀의 핵심은
'verdict 가 예전과 같은가' 이다 — t 가 붙었다고 판정이 흔들리면 그건 버그다.

실행: python3 scripts/_cg463_pair_t_test.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import statistics
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("mec", os.path.join(HERE, "model_engineer_cycle.py"))
mec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mec)

RESULTS = []


def check(name, ok, info=""):
    RESULTS.append((name, bool(ok), info))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {info}" if info else ""))


def _summary(folds_ref, folds_cand, ref="CTL_h5", cand="CAND_h5"):
    return {
        "finished_at": "2026-12-01T09:00:00+00:00",
        "results": [
            {"exp": ref, "folds": {f"fold{i+1}": {"mean": m} for i, m in enumerate(folds_ref)},
             "n_rows_used": 100},
            {"exp": cand, "folds": {f"fold{i+1}": {"mean": m} for i, m in enumerate(folds_cand)},
             "n_rows_used": 100},
        ],
    }


def _run(folds_ref, folds_cand):
    item = {"id": "TEST", "arm_list": ["CAND_h5"], "paired_reference": "CTL_h5"}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(_summary(folds_ref, folds_cand), f)
        path = f.name
    try:
        parsed = mec.parse_baseline_protocol_gap(path, 0, item=item)
        verdict, detail, delta = mec.judge_baseline_protocol_gap(item, parsed)
    finally:
        os.unlink(path)
    return parsed, verdict, detail, delta


def main() -> int:
    ref = [0.5300] * 5
    cand = [0.5400, 0.5500, 0.5600, 0.5500, 0.5400]
    parsed, verdict, detail, delta = _run(ref, cand)
    p = (parsed.get("pairs") or {}).get("CAND_h5") or {}
    ds = p.get("deltas") or []
    exp_t = statistics.mean(ds) / (statistics.pstdev(ds) / len(ds) ** 0.5)
    check("① pairs.t 산식", isinstance(p.get("t"), float) and abs(p["t"] - exp_t) < 0.011,
          f"t={p.get('t')} 기대={round(exp_t, 2)} deltas={ds}")
    check("①b se 병기", isinstance(p.get("se"), float) and p["se"] > 0, f"se={p.get('se')}")
    check("② Δ+0.018 → 노이즈(문턱 불변)", verdict == "노이즈", f"verdict={verdict} delta={delta}")

    parsed2, verdict2, detail2, delta2 = _run([0.5300] * 5, [0.5600, 0.5600, 0.5600, 0.5600, 0.5300])
    check("③ Δ+0.024 → 신호있음(문턱 불변)", verdict2 == "신호있음", f"verdict={verdict2} delta={delta2}")
    check("③b detail 에 짝 t 병기", "짝 t" in detail2, detail2[-90:])

    _p3, verdict3, _d3, delta3 = _run([0.5600] * 5, [0.5200] * 5)
    check("④ Δ−0.04 → 악화", verdict3 == "악화", f"verdict={verdict3} delta={delta3}")

    parsed4, verdict4, _d4, _x4 = _run([0.5400] * 5, [0.5400] * 5)
    p4 = (parsed4.get("pairs") or {}).get("CAND_h5") or {}
    check("⑤ Δ전부0 → t None·판정 노이즈", p4.get("t") is None and verdict4 == "노이즈",
          f"t={p4.get('t')} verdict={verdict4}")

    bad = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} PASS")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
