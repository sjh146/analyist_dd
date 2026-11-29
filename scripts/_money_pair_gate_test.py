#!/usr/bin/env python3
"""parse_money_pair 게이트 밴드 회귀 테스트 (2026-11-30).

계기(실측 사고): 03:07 틱이 CG581(국면 게이트 항목)을 판정하면서
`conditions.fillable.k[*].paired`(무게이트 k 블록)만 읽었다. 그 블록은 같은 덤프를 조건만
바꿔 두 번 채점한 것이라 **CG579 와 비트 동일**했고, 틱 보고에 서로 다른 두 실험이
같은 숫자(Δ+0.2174 t 2.56)로 찍혔다. 게이트 항목의 판정 대상은
`conditions.fillable.gate.bands.on.k[*].pair_vs_control` 이다.

이 테스트가 잠그는 것:
  1) gated 밴드가 파싱된다(ON k10 Δ 0.3121 ≠ 무게이트 0.2174).
  2) judge_gate_contrast 는 ON−OFF 절대차 + Welch t 로 판정한다(CG583 h5 경로 = 노이즈).
  3) 플래그 없는 기존 항목은 종전대로 무게이트 k 블록으로 판정된다(하위호환).
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.chdir(ROOT)

import model_engineer_cycle as m  # noqa: E402

OV = "services/xgboost-ml/reports/overnight/"
fails = []


def chk(name, cond, got=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{got}]" if got else ""))
    if not cond:
        fails.append(name)


print("1) 게이트 밴드 파싱")
p581 = m.parse_money_pair(OV + "cg581_money_gate_v5e9.json", 0)
chk("1-1 파싱 오류 없음", not p581.get("error"), str(p581.get("error"))[:80])
un = p581["per_k"]["10"]["delta"]
on = p581["gated"]["bands"]["on"]["per_k"]["10"]["delta"]
off = p581["gated"]["bands"]["off"]["per_k"]["10"]["delta"]
chk("1-2 무게이트 k10 Δ=0.2174(CG579 재현)", abs(un - 0.2174) < 5e-4, f"{un}")
chk("1-3 게이트 ON k10 Δ=0.3121", abs(on - 0.3121) < 5e-4, f"{on}")
chk("1-4 ON≠무게이트(사고 재발 방지)", abs(on - un) > 0.05, f"Δ차 {on - un:+.4f}")
chk("1-5 게이트 세션 수 보존", p581["gated"]["n_on"] == 168 and p581["gated"]["n_off"] == 67,
    f"{p581['gated']['n_on']}/{p581['gated']['n_off']}")

print("2) 판정 — ON 밴드(CG581) / ON−OFF 대비(CG583)")
v, d, _ = m.judge_money_pair({"id": "T", "judge_k": 10, "judge_on_gate": True}, p581)
chk("2-1 CG581 게이트 ON 밴드 = 신호있음", v == "신호있음", v)
chk("2-2 근거에 '게이트 ON' 절대값 표기", "게이트 ON" in d[:40], d[:60])
vt, dt, dlt = m.judge_money_pair({"id": "T1b", "judge_k": 10, "judge_gate_contrast": True}, p581)
chk("2-2b CG581 ON−OFF 절대 대비는 노이즈(Welch t<2)", vt == "노이즈", vt + " | " + dt[:110])

p583 = m.parse_money_pair(OV + "cg583_h5_on_s1_s1.json", 0)
v2, d2, dlt2 = m.judge_money_pair({"id": "T2", "judge_k": 10, "judge_gate_contrast": True}, p583)
chk("2-3 CG583(h5·stride1) ON−OFF = 노이즈", v2 == "노이즈", v2)
chk("2-4 CG583 Δ≈−0.4075", abs((dlt2 or 0) + 0.4075) < 5e-3, f"{dlt2}")

print("3) 하위호환")
v3, d3, dl3 = m.judge_money_pair({"id": "T3", "judge_k": 10}, p581)
chk("3-1 플래그 없으면 무게이트 블록 사용(Δ 0.2174)", abs((dl3 or 0) - 0.2174) < 5e-4, f"{dl3}")

print("4) 자본 시뮬 파서")
p582 = m.parse_capital_topk_sim(OV + "cg582_capital_k5_on.json", 0)
chk("4-1 자본 파싱 오류 없음", not p582.get("error"), str(p582.get("error"))[:80])
v4, d4, dl4 = m.judge_capital_topk_sim({"id": "T4", "capital": 247000}, p582)
chk("4-2 CG582 k5 24.7만 = 노이즈(충전 0.434<0.5)", v4 == "노이즈", v4)
chk("4-3 충전율 사유 표기", "자본이 병목" in d4, d4[-60:])
p582k10 = m.parse_capital_topk_sim(OV + "cg582_capital_k10_on.json", 0)
v5, d5, _ = m.judge_capital_topk_sim({"id": "T5", "capital": 247000}, p582k10)
chk("4-4 CG582 k10 24.7만 = 노이즈", v5 == "노이즈" and abs((d5 and 0) or 0) == 0, v5)

print("-" * 60)
print(f"{len(fails)} FAIL" if fails else "전부 PASS")
sys.exit(1 if fails else 0)
