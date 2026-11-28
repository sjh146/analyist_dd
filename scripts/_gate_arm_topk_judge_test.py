#!/usr/bin/env python3
"""gate_arm_topk 판정기가 **등록 셀(gate.bands.on)** 을 읽는지 검증 (2026-11-29 CG548/CG549 실측 대응).

문제: 두 항목은 사전등록에 "판정 셀 = gate.bands.on 의 arm" 을 명시했는데 metric 을
      `fillable_topk_expectancy` 로 등록한 탓에 판정기가 게이트를 무시한 전표본 셀을 읽었다.
      CG549 는 전표본 Δ+0.482(t 2.99) → '신호있음' 으로 원장에 남았지만, 등록 셀(ON)은
      arm +0.409%p·t(풀) 1.99 로 문턱(2) 미달이고 OFF(+0.614)가 더 좋아 **게이트는 해로웠다**.

검증: ① 실제 CG549 요약 파일 → '노이즈'(등록 셀 미달) + ON/OFF 비교 문구 포함
      ② 합성 통과 셀 → '신호있음'
      ③ gate 블록이 없으면 '판정불가'
      ④ gate_band='off' 등록도 읽는다
"""
import json
import os
import sys

sys.path.insert(0, "/home/jhshi/analyist_dd/scripts")
import model_engineer_cycle as m

REAL = "/home/jhshi/analyist_dd/services/xgboost-ml/reports/overnight/cg549_150u_k4_gate5_fee0.001.json"
item = {"id": "TESTG", "metric": "gate_arm_topk", "gate_band": "on", "money_k": [4]}
ok = True


def check(name, cond, extra=""):
    global ok
    ok = ok and bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra else ""))


def real_file_case():
    if not os.path.exists(REAL):
        print(f"SKIP 실측 파일 없음: {REAL}")
        return
    parsed = m.parse_fillable_topk_expectancy(REAL, 0.0)
    v, det, _ = m.judge_gate_arm_topk(item, parsed)
    check("실측 CG549 → 노이즈(등록 셀 ON t<2)", v == "노이즈", v)
    check("실측 CG549 → 게이트 해로움 경고", "게이트가 해롭다" in det, det[-120:])
    check("실측 CG549 → ON/OFF 둘 다 보고", "on k=4" in det and "off k=4" in det)
    check("실측 CG549 → gate.bands 사용 표시", "채점" in det)


def synthetic_pass_case():
    good = {"conditions": {"fillable": {"gate": {
        "rule": "trailing_pool", "days": 5, "min_pct": 0.0, "n_scored": 205, "n_on": 129,
        "n_off_sessions": 76,
        "bands": {
            "on": {"n_sessions": 129, "k": {"4": {
                "arm": {"n": 129, "mean": 0.55, "t": 2.6},
                "arm_halves": {"front": {"mean": 0.6}, "back": {"mean": 0.5},
                               "stable": "both_positive"},
                "paired_vs_pool": {"delta_mean": 0.42, "t": 2.4}}}},
            "off": {"n_sessions": 76, "k": {"4": {"arm": {"n": 76, "mean": 0.2}}}},
        }}}}}
    v2, det2, _ = m.judge_gate_arm_topk(item, good)
    check("합성 통과 셀 → 신호있음", v2 == "신호있음", v2[:80])
    check("합성 통과 셀 → 문턱 문구", "t≥2" in det2 and "분할 both_positive" in det2)
    v4, _d4, _ = m.judge_gate_arm_topk({**item, "gate_band": "off"}, good)
    check("gate_band=off 도 판정", v4 in ("노이즈", "신호있음"), v4)


def no_gate_case():
    v3, det3, _ = m.judge_gate_arm_topk(item, {"conditions": {"fillable": {"k": {"4": {}}}}})
    check("게이트 없음 → 판정불가", v3 == "판정불가", v3)
    check("게이트 없음 → 안내 문구", "--gate-rule" in det3)


real_file_case()
synthetic_pass_case()
no_gate_case()
print("\n%s" % ("전부 PASS" if ok else "실패 있음"))
sys.exit(0 if ok else 1)
