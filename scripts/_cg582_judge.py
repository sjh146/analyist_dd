#!/usr/bin/env python3
"""CG582 판정 기록(일회용)."""
import json
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
now = datetime.now(KST).isoformat(timespec="seconds")
P = "docs/QUANT_MODEL_BACKLOG.json"
b = json.load(open(P, encoding="utf-8"))
by = {i["id"]: i for i in b["items"]}

it = by["CG582"]
it["status"] = "done"
it["result"] = {
    "verdict": "부분 충족 — 계좌 양(+)·두 절반 양(+)이지만 슬롯 충전율 0.434 < 사전문턱 0.5 (자본이 병목)",
    "detail": (
        "50억 tier·entry=close·exit=next_open·수수료 왕복 0.21%p·게이트 ON(5세션·문턱 0), 세션 169(2025-10-30~2026-11-12). "
        "k=5: fractional +0.4015%p(t 2.70 · 분할 +0.431/+0.373) · 24.7만원 계좌 +0.2682%/세션(t 3.43 · 충전 0.434 · 투입 0.364 · 분할 +0.366/+0.172) · "
        "100만원 계좌 +0.3502%(t 3.09 · 충전 0.809 · 분할 +0.424/+0.277). "
        "k=4: 24.7만 +0.2566%(t 2.98 · 충전 0.484 · +0.308/+0.206). "
        "k=10: 24.7만 +0.1662%(t 3.47 · 충전 0.275 · +0.226/+0.107). "
        "게이트 OFF 같은 조건 k=5 24.7만: +0.2143%(t 2.71 · 뒤 절반 −0.0147) → 게이트가 뒤 절반을 +0.172 로 되돌린다. "
        "즉 자본 24.7만원에서는 진입가 중앙값 6.3만원 탓에 슬롯(4.94만원)에 못 들어가는 종목이 많아 신호의 43%만 산다. "
        "자본을 100만원으로 올리면 충전 0.809·+0.350%/세션 → 병목은 모델이 아니라 자본."
    ),
    "rc": 0,
}
it["note"] += (
    " | 2026-11-30 02:26 실행·기록: scripts/capital_topk_sim.py 에 --gate-rule trailing_pool(--gate-days/--gate-min-pct) 배선"
    "(기본 OFF). 회귀 확인: 게이트 OFF k=4·5e9 실행이 CG579 실측과 비트 동일(fractional +0.3169·계좌 +0.1988·충전 0.486). "
    "게이트 ON 의 fractional 이 CG581(+0.351 at k5)보다 높은 것은 이 도구가 --max-day-chg 필터를 적용하지 않기 때문(세션 169 vs 168). "
    "⚠ 실행 전제: entry=close = **종가(시간외 종가매매) 매수** → 라이브 단타 경로와 다르며 실주문 계약 변경·승인 필요. "
    "체결률 자체는 데이터에 없어 미검증(상한가·거래정지 제외만 반영)."
)

b["updated_at"] = now
b["updated"] = now
json.dump(b, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("ok")
