#!/usr/bin/env python3
"""CG575 등록 — LBL_overnight_h1 라벨 arm 을 **돈 지표**로 판정한다(멱등)."""
import json
import os

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = os.path.join(PROJ, "docs", "QUANT_MODEL_BACKLOG.json")

ITEM = {
    "id": "CG575",
    "title": ("[돈 지표·라벨축 종결] LBL_overnight_h1(익일시가 라벨)을 AUC 가 아니라 체결가능 "
              "순기대로 판정 — CG573 의 AUC Δ+0.0044(노이즈)는 축 종결 근거가 아니다"),
    "status": "pending",
    "priority": 2,
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": True,
    "arm": "LBL_overnight_h1",
    "metric": "money_pair",
    "summary_out": "services/xgboost-ml/reports/overnight/cg575_money.json",
    "judge_k": "10",
    "hypothesis": (
        "CG573 실측(2026-11-30 00:1x, prod200_v6o_mho·5폴드·3시드): LBL_overnight_h1 의 폴드평균 AUC "
        "0.5510±0.0342 vs 같은 런 대조 LS_quant_q30_h5 0.5466±0.0096 = 짝 Δ+0.0044(양(+) 2/5) → AUC 로는 노이즈다. "
        "그러나 이 arm 은 패널에서 **실 청산창(익일 시가)과 라벨 목표를 일치**시킨 유일한 후보이고, "
        "AUC 노이즈가 돈 노이즈를 함의하지 않는다(실측 2026-10-02: 단일분할 AUC ↔ 다중폴드 OOS AUC 순위상관 −0.81, "
        "AUC ↔ 순기대 상관 +0.10/−0.24). 하드규칙 ⑤('축을 닫을 때도 근거를 돈 지표로 남긴다')에 따라 "
        "익일시가 청산·체결성 필터·수수료 왕복 0.21%p 조건의 세션 짝 순기대로 판정한다."
    ),
    "command": ("cd /home/jhshi/analyist_dd && bash scripts/cg575_run.sh"),
    "counterfactual": (
        "LS_quant_q30_h5 — 같은 런·같은 패널(prod200_v6o_mho)·같은 폴드·같은 5시드의 대조 arm "
        "(h5 종가→종가 라벨 = 현행 계열). 두 arm 의 덤프는 폴드마다 시드 평균 확률이라 세션 짝이 성립한다. "
        "참고: CG573 짝 Δ(AUC) +0.0044 · 같은 런 폴드 std 0.0342(대조 0.0096)"
    ),
    "arm_list": ["LBL_overnight_h1"],
    "success": (
        "사전등록(변경 금지, metric=money_pair 판정기 그대로): k=10 에서 ① 세션 짝 Δ 평균 ≥ +0.10%p "
        "② paired t ≥ 2 ③ 폴드 과반(3/5 이상)에서 Δ>0 ④ 앞/뒤 절반 Δ 부호 동일 → '돈 신호'로 기록"
        "(승격 아님 — 다음은 champion_promote --require-expectancy dry-run) "
        "② 하나라도 미달 → '라벨 축(익일시가) 노이즈'로 돈 근거와 함께 종결하고 데이터 축 대기로 전환 "
        "③ rc≠0·판정불가 → 실행실패로 기록(노이즈 아님)"
    ),
    "expected": (
        "라벨 축을 AUC 가 아니라 돈으로 닫거나 연다. 열리면 다음 밤은 k 격자·자본 제약(24.7만원) 시뮬, "
        "닫히면 남은 레버는 인트라데이(12-09 이력 도달)·패널 v7(12-14) 뿐임을 근거와 함께 확정한다."
    ),
    "cost": "2 arm × 5폴드 × 5시드(200종목·약 5만행) + 돈 지표 1회 ≈ 25분",
    "est_minutes": 40,
    "depends_on": ["CG573"],
    "created_at": "2026-11-30T01:12:00+09:00",
    "note": (
        "2026-11-30 01:1x 엔지니어 자율 신설. 신설 계기: CG573 이 AUC 로 라벨 축을 닫으려 했으나 "
        "하드규칙 ⑤ 위반(돈 근거 없음). 부수 작업: 구동기에 metric=money_pair 파서·판정기 추가"
        "(parse_money_pair/judge_money_pair) — 지금까지 돈 판정은 시드가족(money_seed_family)만 지원해 "
        "단일 런·시드평균 덤프 결과가 '판정불가(parser 없음)'로 닫히던 구멍. 검증: 기존 cg474_money.json 으로 "
        "k=10 Δ−0.6812(t −2.35)·폴드 0/5 로 파싱·판정 재현 확인."
    ),
}


def main():
    with open(P, encoding="utf-8") as f:
        b = json.load(f)
    items = b["items"]
    if any(i.get("id") == ITEM["id"] for i in items):
        print("이미 있음 — 변경 없음")
        return 0
    items.append(ITEM)
    b["updated"] = "2026-11-30T01:12:00+09:00"
    with open(P, "w", encoding="utf-8") as f:
        json.dump(b, f, ensure_ascii=False, indent=2)
    print(f"등록: {ITEM['id']} (총 {len(items)}건)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
