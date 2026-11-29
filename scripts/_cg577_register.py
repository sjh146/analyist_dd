#!/usr/bin/env python3
"""CG577·CG578 백로그 등록(일회용)."""
import json
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
now = datetime.now(KST).isoformat(timespec="seconds")
P = "docs/QUANT_MODEL_BACKLOG.json"
b = json.load(open(P, encoding="utf-8"))
items = b["items"]
have = {i["id"] for i in items}

cg577 = {
    "id": "CG577",
    "title": "[돈 지표·배포 경로] CG576 의 익일시가 라벨 우위(Δ+0.3543%p t 3.78)는 '종가 매수' 가정 또는 '하루 보유' 가정이 만든 것인가 — 진입만 next_open 으로 바꾼 재측정",
    "status": "pending",
    "priority": 1,
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": True,
    "arm": "LBL_overnight_h1",
    "metric": "money_pair",
    "summary_out": "services/xgboost-ml/reports/overnight/cg577_money.json",
    "judge_k": "10",
    "hypothesis": "CG576 실측(2026-11-30 01:29, prod200_v6o_mho·5폴드·5시드): entry=close·exit=next_open 에서 LBL_overnight_h1 이 공정 대조 LBL_close_h1 을 k=10 짝 Δ+0.3543%p(t 3.78, n 260, pos/neg 169/91, folds 4/5, halves +0.476/+0.232, k=3 +0.3337·k=5 +0.3395) 로 이겼고 arm 절대 +0.2522%p/세션 > 0 이다. 그러나 두 가정이 배포 가능성과 직결된다: ① entry=close(신호일 종가 매수)는 라이브 트레이더의 '장중 현재가 진입'과 다르고 ② exit=next_open 은 하루 보유라 단타 계약과 다르다. 진입만 next_open 으로 바꾸면 주문 가능 시점 기준의 순기대가 남는다. 이 재측정 없이 승격 검토로 넘어가면 실행 불가능한 가정 위에 챔피언을 세우는 것이다.",
    "command": "cd /home/jhshi/analyist_dd && timeout 1800 bash scripts/cg577_run.sh",
    "counterfactual": "LBL_close_h1 — 같은 덤프(CG576 산출)·같은 폴드·같은 5시드·같은 청산의 공정 대조 arm. CG576 기록: entry=close·exit=next_open 짝 Δ+0.3543(t 3.78) · AUC 두 arm 0.5470/0.5506(짝 Δ+0.0036 = 문턱 미달)",
    "arm_list": ["LBL_overnight_h1"],
    "success": "사전등록(변경 금지, metric=money_pair 판정은 판정파일=A(단타 경로 entry=next_open·exit=next_close)): k=10 에서 ① 짝 Δ ≥ +0.10%p & paired t ≥ 2 & halves 부호 동일 → '진입 경로 무관 알파'로 기록(다음은 자본 시뮬 CG578 → champion_promote --require-expectancy dry-run). ② A 는 미달인데 B(1일 보유)만 ≥+0.10%p → '익일시가 보유가 필요하다'로 기록하고 실행계약(보유·시간외종가 진입) 승인 항목으로 올린다. ③ 둘 다 <+0.10%p 또는 halves 불일치 → '종가 매수 가정 아티팩트'로 라벨 축을 돈 근거와 함께 닫는다. ④ rc≠0·판정불가 → 실행실패(노이즈 아님)",
    "expected": "CG576 신호의 배포 가능성을 결정한다. 살아남으면 이 축이 23사이클 만의 첫 실질 후보이고, 아니면 익일시가 라벨은 '종가 매수 가정 아티팩트'로 종결된다.",
    "cost": "재학습 없음 — 기존 덤프로 머니 지표 2회 ≈ 5분",
    "est_minutes": 10,
    "depends_on": ["CG576"],
    "created_at": now,
    "note": f"{now[:16]} 엔지니어 자율 신설(틱 규칙 1a: CG576 신호 → 그 설정을 다음 실험의 대조군으로). 판정 파일은 scripts/cg577_run.sh 가 A 결과를 cg577_money.json 으로 복사한다(B 는 cg577_money_hold1.json 기록용). 재학습 없이 진입 모드만 바꾸므로 폴드·시드·행 도메인이 CG576 과 동일하다.",
}

cg578 = {
    "id": "CG578",
    "title": "[돈 지표·자본 제약] CG576/577 의 라벨 축 우위가 실계좌 24.7만원·정수주 제약에서도 남는가 — fractional 지표는 분수주 가정이다",
    "status": "backlog",
    "priority": 2,
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": True,
    "arm": "LBL_overnight_h1",
    "metric": "manual",
    "summary_out": "services/xgboost-ml/reports/overnight/cg578_capital_sim.json",
    "hypothesis": "fillable_topk_expectancy 는 '세션 top-k 동일비중 %p 평균' = 분수주 가정이다. 실계좌 24.7만원·k=4 면 슬롯 예산 6.2만원이라 6.2만원 초과 종목은 0주 매수 불가다. CG576 의 +0.2522%p/세션(arm 절대)이 고가주 위주 표본이라면 계좌 수익률은 0 에 가까울 수 있다 → capital_topk_sim 으로 정수주·충전율·미매수를 함께 본다.",
    "command": "cd /home/jhshi/analyist_dd && timeout 1800 bash scripts/cg578_run.sh",
    "counterfactual": "같은 덤프의 LBL_close_h1(공정 대조) · fractional 지표 재현(A) 을 같은 세션·같은 청산에서 병기. 기록: CG576 Δ+0.3543%p(t 3.78 · entry close · exit next_open)",
    "arm_list": ["LBL_overnight_h1"],
    "success": "사전등록(변경 금지): ① 자본 24.7만원·k 4/10 에서 계좌 순수익률 > 0 & 대조 대비 Δ ≥ +0.10%p/세션 & 슬롯 충전율 ≥ 0.5 → '자본 제약 통과'로 기록(champion_promote --require-expectancy dry-run 후보) ② 충전율 < 0.5 또는 Δ < +0.10%p → '자본 제약에서 소멸'로 기록하고 k·min-price 조정안을 별도 항목으로 등록 ③ rc≠0 → 실행실패",
    "expected": "지표(%p 평균)와 계좌(원)의 간극을 수치로 확정한다. 지금까지 승격 후보가 없었던 이유 중 하나가 이 간극이었다.",
    "cost": "자본 시뮬 2회(자본 5구간 × k 4/10) ≈ 10분",
    "est_minutes": 20,
    "depends_on": ["CG577"],
    "created_at": now,
    "note": f"{now[:16]} 엔지니어 자율 신설(CG577 후속 예약 — CG577 이 ①/② 로 판정되면 pending 승격). scripts/capital_topk_sim.py·scripts/cg578_run.sh 사용.",
}

for it in (cg577, cg578):
    if it["id"] not in have:
        items.append(it)
b["updated_at"] = now
b["updated"] = now
json.dump(b, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("등록:", [i["id"] for i in (cg577, cg578)], "총", len(items))
