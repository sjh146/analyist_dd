#!/usr/bin/env python3
"""CG581 판정 기록 + CG582 등록(일회용)."""
import json
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
now = datetime.now(KST).isoformat(timespec="seconds")
P = "docs/QUANT_MODEL_BACKLOG.json"
b = json.load(open(P, encoding="utf-8"))
items = b["items"]
by = {i["id"]: i for i in items}

cg581 = by["CG581"]
cg581["status"] = "done"
cg581["result"] = {
    "verdict": "신호있음(국면 게이트 후보) — 사전등록 ① 충족",
    "detail": (
        "50억 tier·trailing_pool(5세션·문턱 0)·entry=close·exit=next_open: ON 168세션 / OFF 67세션(채점 235). "
        "게이트 ON k=10 arm 절대 +0.293%p(t 2.12) · 대조 −0.019 · 짝Δ +0.312(t 3.51) · 분할 both_positive [+0.354/+0.233]. "
        "k=5 +0.351(t 2.43) 짝Δ +0.383(t 3.63) 분할 [+0.346/+0.356] · k=3 +0.301(t 1.90) 짝Δ +0.325(t 2.64) [+0.300/+0.303]. "
        "게이트 OFF k=10 −0.099 · 짝Δ +0.163 (분할 +0.165/−0.355). "
        "10억 tier ON k=10 +0.293 / 짝Δ +0.334 (동일 패턴). → 게이트가 최근 절반의 음수를 +0.233 으로 되돌렸다."
    ),
    "rc": 0,
}
cg581["note"] += (
    " | 2026-11-30 02:20 1차 실행은 게이트 블록에 대조·짝Δ 가 없어(측정기 한계) 판정 불가였고, "
    "구동기는 ungated k 섹션을 읽어 '신호있음'(CG579 와 동일 숫자)으로 오판했다. 수리: fillable_topk_expectancy.py "
    "게이트 밴드에 control·pair_vs_control 추가(JSON 키 추가·기존 키 불변) + 로그에 짝Δ 출력. "
    "회귀 _fillable_entry_test·_fillable_topk_judge_test ALL PASS. "
    "| 2026-11-30 02:23 재실행 판정(사전등록 ①): 게이트 ON k=10 뒤 절반 +0.233>0 · 짝Δ +0.312≥+0.10 · t 3.51≥2 · ON 168≥60 → "
    "'국면 게이트 후보'. ⚠ 단 ① 여전히 entry=close(시간외 종가매매) 전제 = 실행계약 변경 필요 ② in-sample 게이트 선택 "
    "③ 자본 24.7만원 정수주·수수료 반영 계좌 수익률 미측정 → CG582 로 이관."
)

cg582 = {
    "id": "CG582",
    "title": "[돈 지표·자본 제약] CG581 국면 게이트 후보(ON k=5 +0.351%p t 2.43)를 실계좌 24.7만원·정수주로 환산하면 얼마인가 — capital_topk_sim 에 trailing_pool 게이트 배선",
    "status": "pending",
    "priority": 1,
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": True,
    "arm": "LBL_overnight_h1",
    "metric": "manual",
    "summary_out": "services/xgboost-ml/reports/overnight/cg582_capital_gate.json",
    "hypothesis": "CG581 실측(2026-11-30 02:23, 50억 tier): 게이트 ON k=10 arm 절대 +0.293%p(t 2.12·짝Δ +0.312 t 3.51·분할 [+0.354/+0.233]) · k=5 +0.351(t 2.43). 그러나 이는 분수주·동일비중 %p 지표다. 실계좌 24.7만원·k=5 면 슬롯 4.9만원 → 진입가 중앙값 6.2만원의 top-k 는 절반이 0주가 된다(CG579 실측: k=4 충전율 0.49·k=10 0.26). 게이트로 세션을 줄이면 충전율은 더 떨어진다 → 계좌 수익률이 남는지 정수주 시뮬로 확인해야 배포 후보가 성립한다.",
    "command": "cd /home/jhshi/analyist_dd && timeout 2400 bash scripts/cg582_run.sh",
    "counterfactual": "같은 조합의 fractional 지표(CG581: ON k=5 +0.351 · k=10 +0.293)와 게이트 OFF(CG579: k=10 +0.189). 계좌 수익률이 fractional 의 몇 %인지가 판정 대상.",
    "arm_list": ["LBL_overnight_h1"],
    "success": "사전등록(변경 금지, 자본 24.7만원·k 4/5/10·게이트 ON·50억 tier): ① 계좌 순수익률 > 0 & 충전율 ≥ 0.5 & 세션 절반 모두 > 0 → '배포 후보'(다음은 champion_promote --require-expectancy dry-run + 실행계약 승인 요청) ② 충전율 < 0.5 또는 뒤 절반 ≤ 0 → '자본 제약에서 소멸'로 기록하고 k·가격상한 조정안을 별도 등록 ③ rc≠0 → 실행실패",
    "expected": "지표(%p)와 계좌(원)의 간극을 게이트 조합에서 확정한다. 통과하면 23사이클 만의 첫 배포 후보이고, 실패하면 실행계약 승인 요청 자체를 하지 않는다(불필요한 승인 요청 방지).",
    "cost": "capital_topk_sim 게이트 배선(소규모) + 시뮬 3회 ≈ 20분",
    "est_minutes": 30,
    "depends_on": ["CG581"],
    "created_at": now,
    "note": f"{now[:16]} 엔지니어 자율 신설(CG581 후속). 선행 작업: scripts/capital_topk_sim.py 에 --gate-rule trailing_pool --gate-days 5 --gate-min-pct 0 배선(trailing_pool_gate 재사용, 기본 OFF = 기존 동작 비트 동일).",
}

if "CG582" not in by:
    items.append(cg582)
b["updated_at"] = now
b["updated"] = now
json.dump(b, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("ok", len(items))
