#!/usr/bin/env python3
"""CG583 등록(일회용)."""
import json
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
now = datetime.now(KST).isoformat(timespec="seconds")
P = "docs/QUANT_MODEL_BACKLOG.json"
b = json.load(open(P, encoding="utf-8"))
items = b["items"]
have = {i["id"] for i in items}

it = {
    "id": "CG583",
    "title": "[돈 지표·라이브 경로] 국면 게이트(trailing_pool 5세션)를 현행 h5 챔피언 계열 경로에 적용하면 절대 순기대가 오르는가 — 실행계약 변경 없는 유일한 레버",
    "status": "pending",
    "priority": 1,
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": True,
    "arm": "LS_quant_q30_h5",
    "metric": "money_pair",
    "summary_out": "services/xgboost-ml/reports/overnight/cg583_h5_gate_s1.json",
    "judge_k": "10",
    "hypothesis": "CG581/582 실측(2026-11-30 02:2x): trailing_pool 게이트가 익일시가 후보의 뒤 절반을 +0.172~+0.233%p 로 되돌렸다(ON 169세션·계좌 +0.268%/세션 t 3.43). 게이트는 '언제 사는가'만 바꾸므로 실행계약 변경이 없다 — 현행 h5 라이브 경로에도 그대로 적용할 수 있는 유일한 저비용 레버다. 예비 실측(52억 tier·stride 5·게이트 OFF): k=10 arm +0.788%p(t 2.59) vs 대조 −0.720, Δ+1.231 이나 표본 55세션뿐이고 게이트 ON 은 24세션으로 줄어 판정 불가였다 → stride 1/5 병기로 표본을 확보해 판정한다.",
    "command": "cd /home/jhshi/analyist_dd && timeout 1800 bash scripts/cg583_run.sh",
    "counterfactual": "같은 h5 덤프·같은 폴드·같은 청산의 게이트 OFF(= 현행 경로 재현) + 공정 대조 LBL_close_h1. 기록: 게이트 OFF stride5 k10 arm +0.788(t 2.59 · n 55) · 게이트 ON stride5 은 24세션(판정 불가)",
    "arm_list": ["LS_quant_q30_h5"],
    "success": "사전등록(변경 금지, 판정파일=stride 1 k=10): ① 게이트 ON 절대 순기대 > 게이트 OFF + 0.10%p & t ≥ 2 & 두 절반 모두 > 0 → '라이브 경로 게이트 후보'(승격은 dry-run 뒤 별도) ② 개선 < +0.10%p 또는 부호 불일치 → '게이트는 익일시가 라벨 특이'로 기록하고 라벨 축 종결 근거를 보강 ③ 게이트 ON 세션 < 60 → 표본 부족으로 판정 보류(더 긴 창 필요) ④ rc≠0 → 실행실패",
    "expected": "게이트를 라이브 경로에 쓸 수 있는지 확정한다. 되면 실행계약·승인 없이 개선 가능한 첫 항목이고, 안 되면 라벨 축은 완전히 닫힌다.",
    "cost": "재학습 없음 — 머니 지표 4회 ≈ 10분",
    "est_minutes": 15,
    "depends_on": ["CG582"],
    "created_at": now,
    "note": f"{now[:16]} 엔지니어 자율 신설. ⚠ h5 는 보유창 중첩이라 stride 1 의 t 는 낙관적 — stride 5 값을 반드시 병기해 판정하라(전례: CG568/569 의 stride 경고).",
}
if "CG583" not in have:
    items.append(it)
b["updated_at"] = now
b["updated"] = now
json.dump(b, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("ok", len(items))
