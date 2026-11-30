#!/usr/bin/env python3
"""자본 시뮬 판정기가 **항목의 사전등록 문턱**을 존중하는지 잠그는 회귀 테스트 (2026-11-30).

계기(실측 사고): CG585 사전등록은 '계좌 순수익 ≥ +0.3746%p(= 대조 +0.2746 + 0.10)'였다.
기계 판정은 avg>0 · 충전≥0.9 · 분할>0 만 보므로 +0.3497 을 **신호있음**으로 찍었고,
원장에도 '신호있음'이 두 번 남았다(사전등록으로는 Δ+0.0751 < +0.10 = 무효).
이 테스트가 잠그는 것:
  1) min_avg_pct 미달 → 노이즈(사유 표기)
  2) min_delta_pct·counterfactual_pct 미달 → 노이즈(Δ 표기)
  3) 두 필드를 주지 않은 기존 항목은 종전과 동일(하위호환 = 신호있음)
  4) 충족하는 등록은 신호있음 + '충족' 문구
  5) 실측 산출물(CG585 k2 backfill)로 등록 조건을 걸면 노이즈
"""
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


PARSED = {
    "k": 2, "entry": "close", "exit": "next_open", "horizon": 1, "fee": 0.21,
    "n_sessions": 169, "pick_price_median": 63000, "gate": {"rule": "trailing_pool"},
    "fractional": {"avg_pct": 0.3777},
    "by_capital": {"247000": {"avg_pct": 0.3497, "t": 2.10, "sd": 2.2,
                              "pos_sessions_pct": 55.0, "n_sessions": 169,
                              "worst": -5.0, "best": 7.0, "fill": 1.0, "deployed": 0.847,
                              "halves": {"front": 0.415, "back": 0.285},
                              "slot_budget": 123500, "delta_vs_fractional": -0.028}},
}

print("1) min_avg_pct 미달 → 노이즈")
v, d, _ = m.judge_capital_topk_sim(
    {"id": "T1", "capital": 247000, "min_avg_pct": 0.3746}, PARSED)
chk("1-1 사전등록 절대문턱 미달은 노이즈", v == "노이즈", v)
chk("1-2 사유에 '사전등록 절대문턱' 표기", "사전등록 절대문턱" in d, d[-80:])

print("2) min_delta_pct·counterfactual_pct 미달 → 노이즈")
v2, d2, _ = m.judge_capital_topk_sim(
    {"id": "T2", "capital": 247000, "min_delta_pct": 0.10, "counterfactual_pct": 0.2746}, PARSED)
chk("2-1 Δ+0.0751 < +0.10 → 노이즈", v2 == "노이즈", v2)
chk("2-2 사유에 Δ문턱 표기", "사전등록 Δ문턱" in d2, d2[-90:])

print("3) 하위호환 — 필드 없는 항목은 종전과 동일")
v3, d3, _ = m.judge_capital_topk_sim({"id": "T3", "capital": 247000}, PARSED)
chk("3-1 필드 없으면 신호있음(종전 동작)", v3 == "신호있음", v3)
chk("3-2 종전 문구 유지", "문턱 충족" in d3, d3[-50:])
chk("3-3 사전등록 문구가 없음", "사전등록 절대문턱" not in d3, d3[-60:])

print("4) 문턱을 충족하면 신호있음")
v4, d4, _ = m.judge_capital_topk_sim(
    {"id": "T4", "capital": 247000, "min_avg_pct": 0.30,
     "min_delta_pct": 0.05, "counterfactual_pct": 0.2746}, PARSED)
chk("4-1 충족 → 신호있음", v4 == "신호있음", v4)
chk("4-2 '충족' 문구 표기", "절대문턱 충족" in d4 and "Δ문턱 충족" in d4, d4[-120:])

print("5) 실측 산출물(CG585 k2 backfill) 재판정")
path = OV + "cg585_cap_k2_backfill.json"
if os.path.exists(path):
    p = m.parse_capital_topk_sim(path, 0)
    chk("5-1 파싱 오류 없음", not p.get("error"), str(p.get("error"))[:80])
    v5, d5, _ = m.judge_capital_topk_sim(
        {"id": "T5", "capital": 247000, "min_avg_pct": 0.3746}, p)
    chk("5-2 사전등록 기준으로는 노이즈(기계 신호있음 정정)", v5 == "노이즈", v5)
    v5b, _, _ = m.judge_capital_topk_sim({"id": "T5b", "capital": 247000}, p)
    chk("5-3 필드 없으면 신호있음(사고 재현 = 왜 고쳤는지)", v5b == "신호있음", v5b)
else:
    chk("5-0 산출물 없음(건너뜀)", True, path)

print("6) 문자열로 등록된 문턱도 숫자로 해석한다")
v6, d6, _ = m.judge_capital_topk_sim(
    {"id": "T6", "capital": 247000, "min_avg_pct": "0.3746"}, PARSED)
chk("6-1 문자열 문턱도 적용(노이즈)", v6 == "노이즈", v6)
chk("6-2 '미적용' 경고 없음", "사전등록 미적용" not in d6, d6[-60:])

print("7) 조용한 무시 금지 — 숫자가 아니거나 짝이 없으면 경고를 남긴다")
v7, d7, _ = m.judge_capital_topk_sim(
    {"id": "T7", "capital": 247000, "min_avg_pct": "abc"}, PARSED)
chk("7-1 해석 불가 문턱은 판정을 바꾸지 않되 경고", v7 == "신호있음" and "숫자 아님" in d7, d7[-70:])
v8, d8, _ = m.judge_capital_topk_sim(
    {"id": "T8", "capital": 247000, "min_delta_pct": 0.10}, PARSED)
chk("7-2 counterfactual_pct 없으면 경고", "사전등록 미적용" in d8, d8[-90:])

print("-" * 60)
print(f"{len(fails)} FAIL" if fails else "전부 PASS")
sys.exit(1 if fails else 0)
