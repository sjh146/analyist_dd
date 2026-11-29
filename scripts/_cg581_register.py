#!/usr/bin/env python3
"""CG580 정직 판정 기록 + CG581 등록(일회용)."""
import json
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
now = datetime.now(KST).isoformat(timespec="seconds")
P = "docs/QUANT_MODEL_BACKLOG.json"
b = json.load(open(P, encoding="utf-8"))
items = b["items"]
by = {i["id"]: i for i in items}

cg580 = by["CG580"]
cg580["status"] = "done"
cg580["result"] = {
    "verdict": "노이즈 — 신호 사망 확정(사전등록 ②)",
    "detail": (
        "exit=next_close(1일 보유)·50억 tier·k=10: 짝 Δ+0.1130%p(t 0.77 · n 260 · pos/neg 122/138) · "
        "폴드 Δ>0 1/5 · halves 앞 +0.472 / 뒤 −0.246 · arm 절대 −0.1944 vs 대조 −0.3073 "
        "· k=3 +0.2622 · k=5 +0.1759. 보유를 갭 구간에서 하루로 늘려도 뒤 절반이 −0.246 으로 더 나빠졌다 → "
        "'갭 프리미엄 소진'이 아니라 **최근 130세션 선택 알파 부재**. 라벨 축(익일시가·종가매수) 종결."
    ),
    "rc": 0,
}
cg580["note"] += (
    " | 2026-11-30 02:18 판정(사전등록 ②): 청산을 next_close 로 늘려도 뒤 절반 Δ−0.246·폴드승률 1/5 → "
    "신호 사망 확정. 라벨 축 종결 근거: ① 진입 next_open 이면 Δ 소멸(CG577) ② 유동성 50억에서 뒤 절반 음수(CG579) "
    "③ 보유 확대도 회복 없음(CG580)."
)

cg581 = {
    "id": "CG581",
    "title": "[돈 지표·국면 게이트] 라벨 축의 남은 조각 — 진입 시점에 알 수 있는 trailing_pool 국면 게이트(과거 5세션 풀수익>0)가 최근 절반의 절대 기대를 양(+)으로 되돌리는가",
    "status": "pending",
    "priority": 1,
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": True,
    "arm": "LBL_overnight_h1",
    "metric": "money_pair",
    "summary_out": "services/xgboost-ml/reports/overnight/cg581_money.json",
    "judge_k": "10",
    "hypothesis": "CG579/580 실측(2026-11-30 02:1x): 종가→익일시가 알파는 앞 절반(2025-10~2026-05) +0.527, 뒤 절반(2026-05~11) −0.150~−0.246 으로 최근 6개월 절대 기대가 음수다. 뒤 절반은 대조군도 −0.186 이라 시장 전체 익일 갭이 음수(beta)일 가능성이 있다. 그러면 모델을 바꾸는 것이 아니라 **어느 세션에 사는가**가 문제이고, CG304 의 trailing_pool 게이트(과거 5세션 종목동일비중 풀수익 > 0 인 세션에만 진입, lookahead 없음)가 이를 예측할 수 있는지가 남은 저비용 레버다.",
    "command": "cd /home/jhshi/analyist_dd && timeout 2400 bash scripts/cg581_run.sh",
    "counterfactual": "게이트 OFF 같은 조건(50억·k=10·entry close·exit next_open) = CG579 기록: Δ+0.2174(t 2.56) · 앞 +0.527/뒤 −0.150 · arm 절대 +0.1886 · 대조 −0.0288. 게이트 ON/OFF 는 같은 덤프·같은 폴드다.",
    "arm_list": ["LBL_overnight_h1"],
    "success": "사전등록(변경 금지, 판정파일=50억 tier 게이트 ON): k=10 에서 ① 뒤 절반 arm 절대 > 0 & 짝 Δ ≥ +0.10%p & t ≥ 2 & 게이트 ON 세션 ≥ 60 → '국면 게이트 후보'로 기록(다음은 자본 시뮬·dry-run) ② 뒤 절반 arm 절대 ≤ 0 또는 t < 2 → 라벨 축을 돈 근거로 **완전 종결**하고 데이터 축(인트라데이 12-21·패널 v7 12-14) 대기로 전환 ③ rc≠0 → 실행실패",
    "expected": "23사이클 누적 실패의 마지막 저비용 가설을 검정한다. 실패하면 '조정·라벨 축 전부 소진'이 수치로 확정되고, 다음 레버는 데이터 축(수집 복구·인트라데이)뿐임이 근거와 함께 남는다.",
    "cost": "재학습 없음 — 게이트 ON 머니 지표 2회 ≈ 5분",
    "est_minutes": 10,
    "depends_on": ["CG580"],
    "created_at": now,
    "note": f"{now[:16]} 엔지니어 자율 신설(CG580 후속). 게이트는 scripts/fillable_topk_expectancy.py --gate-rule trailing_pool(--gate-days 5 --gate-min-pct 0) 기존 구현 재사용 — 코드 변경 없음.",
}

if "CG581" not in by:
    items.append(cg581)
b["updated_at"] = now
b["updated"] = now
json.dump(b, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("ok", len(items))
