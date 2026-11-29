#!/usr/bin/env python3
"""CG579 등록 + CG577/CG578 정리(일회용)."""
import json
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
now = datetime.now(KST).isoformat(timespec="seconds")
P = "docs/QUANT_MODEL_BACKLOG.json"
b = json.load(open(P, encoding="utf-8"))
items = b["items"]
by = {i["id"]: i for i in items}

cg577 = by["CG577"]
cg577["note"] += (
    " | 2026-11-30 02:09 첫 실행 = 측정기 한계로 판정불가: exit=next_close 는 entry=next_open 과 "
    "인덱스가 같아(j==e) 전 행이 '같은 가격'으로 폐기 → 세션 0. 수리: fillable_topk_expectancy.py 에 "
    "exit=same_day 신설(entry=next_open 전용, j==e 허용) + entry=close 조합은 SystemExit. "
    "회귀: _fillable_entry_test 3/3 PASS · _fillable_topk_judge_test PASS · entry=close+exit=next_open 기존 의미 비트 동일."
    " | 2026-11-30 02:12 판정(사전등록 ③): A(단타 경로) k=10 짝 Δ−0.0908%p(t −0.81, n 260, pos/neg 130/130) · "
    "폴드 Δ>0 2/5 · halves +0.150/−0.331(부호 불일치) · arm 절대 −0.5492 vs 대조 −0.4583 (풀평균 −0.492) | "
    "B(1일 보유) k=10 Δ+0.111%p(t 0.76) · arm 절대 −0.247 vs 대조 −0.358 (풀평균 −0.271) → "
    "**진입을 next_open 으로 바꾸면 CG576 의 Δ+0.3543 은 소멸**한다. 결론: 알파는 '종가→익일시가 갭' 자체이며 "
    "종가 매수(시간외 종가매매)에서만 잡힌다 → 다음 질문은 CG579(유동성·자본 제약)로 이관."
)

cg578 = by["CG578"]
cg578["status"] = "done"
cg578["result"] = {"verdict": "통합", "detail": "CG579 로 통합 실행(자본 시뮬 포함) — 별도 실행하지 않음"}
cg578["note"] += " | 2026-11-30 02:1x CG579 로 통합(중복 실행 방지)."

cg579 = {
    "id": "CG579",
    "title": "[돈 지표·실행가능성] CG576 의 종가매수 알파(Δ+0.3543%p t 3.78)가 시간외 종가매매로 집을 수 있는 유동성·가격·자본 구간에서도 남는가",
    "status": "pending",
    "priority": 1,
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": True,
    "arm": "LBL_overnight_h1",
    "metric": "money_pair",
    "summary_out": "services/xgboost-ml/reports/overnight/cg579_money.json",
    "judge_k": "10",
    "hypothesis": "CG577 실측(2026-11-30 02:12): 진입을 next_open 으로 바꾸면 Δ 가 소멸한다(단타 경로 k=10 Δ−0.0908 t −0.81 · 1일 보유 Δ+0.111 t 0.76). 따라서 CG576 의 Δ+0.3543%p 는 '종가→익일시가 갭'을 종가에 사는 알파다. 종가 매수는 KRX 시간외 종가매매(종가 체결)로 실행 가능하지만 체결은 유동성에 좌우된다 → 유동성 10억/50억/100억·가격 ≤5만원·k 격자에서 Δ 가 유지되는지, 실계좌 24.7만원 정수주 제약(capital_topk_sim)에서 계좌 수익률이 남는지 확인한다. 유동성 낮은 종목에서만 신호가 살아 있으면 실행 불가 후보로 기록해야 한다.",
    "command": "cd /home/jhshi/analyist_dd && timeout 2400 bash scripts/cg579_run.sh",
    "counterfactual": "LBL_close_h1(같은 덤프·같은 폴드·같은 5시드·같은 청산의 공정 대조). 기준 기록: CG576 10억 조건 k=10 Δ+0.3543(t 3.78 · arm 절대 +0.2522 vs 대조 −0.1020) · k=3 +0.3337 · k=5 +0.3395 · CG577 진입 next_open 시 Δ 소멸",
    "arm_list": ["LBL_overnight_h1"],
    "success": "사전등록(변경 금지, 판정파일=유동성 50억 계층): k=10 에서 ① 짝 Δ ≥ +0.10%p & t ≥ 2 & halves 부호 동일 → '실행가능 후보'(다음은 champion_promote --require-expectancy dry-run + 실행계약(시간외 종가 진입) 승인 요청) ② Δ < +0.10%p 또는 t < 2 → '유동성·자본 제약에서 소멸'로 기록하고 라벨 축을 닫는다 ③ 유동성 계층을 올릴수록 Δ 가 커지면 '저유동성 아티팩트'로 기록(승격 금지) ④ rc≠0 → 실행실패",
    "expected": "23사이클 만의 첫 실질 후보를 '실행 가능/불가'로 확정한다. 통과하면 승인 항목(실주문 경로: 시간외 종가 진입 + 익일 시가 청산)을 수치와 함께 올린다.",
    "cost": "머니 지표 4회(유동성·가격 계층) + 자본 시뮬 2회(자본 2구간 × k 4/10) ≈ 10분",
    "est_minutes": 20,
    "depends_on": ["CG577"],
    "created_at": now,
    "note": f"{now[:16]} 엔지니어 자율 신설(틱 규칙 1b: CG577 노이즈 → 축을 닫지 않고 '실행가능성'으로 좁힘). 근거: CG577 이 Δ 소멸을 확인해 알파의 원천이 종가→익일시가 갭임을 확정했으므로, 남은 질문은 '그 갭을 실제로 살 수 있느냐'다. CG578(자본 시뮬)은 이 항목에 통합.",
}

if "CG579" not in by:
    items.append(cg579)
b["updated_at"] = now
b["updated"] = now
json.dump(b, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("ok", len(items))
