#!/usr/bin/env python3
"""CG579 정직 판정 기록 + CG580 등록(일회용)."""
import json
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
now = datetime.now(KST).isoformat(timespec="seconds")
P = "docs/QUANT_MODEL_BACKLOG.json"
b = json.load(open(P, encoding="utf-8"))
items = b["items"]
by = {i["id"]: i for i in items}

cg579 = by["CG579"]
cg579["status"] = "done"
cg579["result"] = {
    "verdict": "신호 아님(시간 감쇠) — 사전등록 ① 미충족",
    "detail": (
        "유동성 계층별 k=10 짝 Δ(entry=close·exit=next_open·수수료 0.21%p·체결성 ON): "
        "10억 +0.3543(t 3.78) · 50억 +0.2174(t 2.56) · 100억 +0.1863(t 2.58) · 50억+가격≤5만 +0.1813(t 3.03). "
        "그러나 halves: 50억 앞 +0.527 / 뒤 −0.150(대조 뒤 −0.186) · 100억 앞 +0.497 / 뒤 −0.146 · "
        "10억 앞 +0.493 / 뒤 +0.012 → **동전 절반이 부호 불일치**로 사전등록 ①(halves 부호 동일) 미충족. "
        "자본 24.7만원 정수주 시뮬(50억·k4): 계좌 +0.1988%/세션(t 2.30 · 충전 0.49 · 앞 +0.400/뒤 −0.0009) · "
        "k10: +0.1219%/세션(t 2.89 · 충전 0.26 · 앞 +0.2495/뒤 −0.0047). "
        "즉 최근 130세션 선택 알파 ≈ +0.036%p(50억) = 0. 구동기 자동판정은 '신호있음'이었으나 그 판정기는 halves 를 보지 않는다."
    ),
    "rc": 0,
}
cg579["note"] += (
    " | 2026-11-30 02:15 실측·정직 판정: 평균·t·폴드승률은 통과(50억 k=10 Δ+0.2174 t2.56 · 4/5)했으나 "
    "**최근 절반 Δ −0.150(대조 −0.186)** 로 사전등록 ① 미충족 → '실행가능 후보' 아님. "
    "라벨 축(익일시가·종가매수)은 돈 근거와 함께 종결 후보. 다음은 CG580(보유 확대가 감쇠를 되돌리는가)로 "
    "'신호 사망'과 '갭 소진'을 분리한다. 승격 제안 없음."
)

cg580 = {
    "id": "CG580",
    "title": "[돈 지표·라벨축 최종] CG579 의 최근 절반 소멸(Δ−0.150 · 대조 −0.186)은 '익일 갭 프리미엄 소진'인가 '신호 사망'인가 — 청산을 익일 종가로 늘린 재측정",
    "status": "pending",
    "priority": 1,
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": True,
    "arm": "LBL_overnight_h1",
    "metric": "money_pair",
    "summary_out": "services/xgboost-ml/reports/overnight/cg580_money.json",
    "judge_k": "10",
    "hypothesis": "CG579 실측(2026-11-30 02:15): entry=close·exit=next_open 에서 50억 tier k=10 짝 Δ+0.2174%p(t 2.56) 이지만 앞 절반 +0.527 / 뒤 절반 −0.150, 대조 뒤 절반도 −0.186 이다. 보유가 '갭 한 구간'뿐이므로, 최근 절반이 음수인 이유는 ① 시장 전체 익일 갭이 음수(베타) 또는 ② 갭 프리미엄 소진 중 하나다. 청산을 익일 종가(close→next_close, 1일 보유)로 늘려 갭 이후 장중 드리프트까지 포함하면 두 원인이 갈린다: 신호가 살아 있으면 뒤 절반 Δ 가 양수로 회복되고(보유 확대 레버·실행 가능: 시간외 종가 매수→익일 종가 매도), 0 이면 신호 자체가 죽은 것이다.",
    "command": "cd /home/jhshi/analyist_dd && timeout 2400 bash scripts/cg580_run.sh",
    "counterfactual": "LBL_close_h1(같은 덤프·같은 폴드·같은 5시드·같은 청산). 기준 기록: 같은 덤프의 exit=next_open 50억 k=10 Δ+0.2174(t 2.56, 앞 +0.527/뒤 −0.150) · 10억 +0.3543(t 3.78, 앞 +0.493/뒤 +0.012)",
    "arm_list": ["LBL_overnight_h1"],
    "success": "사전등록(변경 금지, 판정파일=50억 tier): k=10 에서 ① 뒤 절반 Δ ≥ +0.10%p & 전체 짝 Δ ≥ +0.10%p & t ≥ 2 → '보유 확대 레버'로 기록(다음은 자본 시뮬·dry-run) ② 뒤 절반 Δ < +0.05%p → '신호 사망'으로 라벨 축을 돈 근거와 함께 완전 종결하고 데이터 축(인트라데이 12-21·패널 v7 12-14)으로 이동 ③ rc≠0 → 실행실패",
    "expected": "라벨 축을 열지 닫을지 최종 확정한다. 열리면 23사이클 만의 첫 배포 후보(보유 1일), 닫히면 남은 레버는 데이터 축뿐임이 돈 근거로 못박힌다.",
    "cost": "재학습 없음 — 머니 지표 2회 ≈ 5분",
    "est_minutes": 10,
    "depends_on": ["CG579"],
    "created_at": now,
    "note": f"{now[:16]} 엔지니어 자율 신설(틱 규칙 1b: CG579 감쇠 → 축을 바로 닫지 않고 '갭 소진 vs 신호 사망'을 분리). 재학습 없이 청산 모드만 바꾼다.",
}

if "CG580" not in by:
    items.append(cg580)
b["updated_at"] = now
b["updated"] = now
json.dump(b, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("ok", len(items))
