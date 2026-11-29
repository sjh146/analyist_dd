#!/usr/bin/env python3
"""CG576 등록 — CG575 의 돈 신호가 '라벨-청산 정합'인지 '알파'인지 공정 대조로 분리(멱등)."""
import json
import os

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = os.path.join(PROJ, "docs", "QUANT_MODEL_BACKLOG.json")

ITEM = {
    "id": "CG576",
    "title": ("[돈 지표·라벨축 후속] CG575 의 Δ+0.2639%p(t 3.01)는 라벨-청산 정합 효과인가 알파인가 — "
              "같은 h1 라벨(LBL_close_h1)을 공정 대조군으로 둔 재측정"),
    "status": "pending",
    "priority": 1,
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": True,
    "arm": "LBL_overnight_h1",
    "metric": "money_pair",
    "summary_out": "services/xgboost-ml/reports/overnight/cg576_money_fair.json",
    "judge_k": "10",
    "hypothesis": (
        "CG575 실측(2026-11-30 01:22, prod200_v6o_mho·5폴드·5시드·전 유니버스 덤프, 익일시가 청산, "
        "체결성 25%/10억·수수료 왕복 0.21%p): LBL_overnight_h1 k=10 절대 +0.2522%p/세션(n 260)·"
        "대조 LS_quant_q30_h5 −0.0366%p · 짝 Δ+0.2639%p(t 3.01 · pos/neg 155/99 · 앞/뒤 절반 +0.336/+0.240) "
        "· k=3 +0.2792(t 2.14) · k=5 +0.2983(t 2.87). 문제: 대조군은 **h5 라벨**인데 청산은 **h1(익일시가)** 이라 "
        "지평이 어긋나 있다 → 이득이 '라벨과 청산을 맞춘 효과'일 수 있다. 같은 h1 라벨(LBL_close_h1, "
        "종가→종가 1일)을 대조군으로 두면 '익일시가로 재는 것이 close-to-close 보다 나은가'만 남는다."
    ),
    "command": "cd /home/jhshi/analyist_dd && timeout 5400 bash scripts/cg576_run.sh",
    "counterfactual": (
        "LBL_close_h1 — 같은 h1 지평의 종가→종가 라벨 arm(같은 런·같은 패널·같은 폴드·같은 5시드). "
        "보조 기록: LS_quant_q30_h5(h5 라벨) 대조 = CG575 재현용(cg576_money_h5ctl.json). "
        "CG575 실측: overnight vs h5 Δ+0.2639(t 3.01) · AUC 는 두 arm 모두 0.5470/0.5506(Δ+0.0036, 문턱 미달)"
    ),
    "arm_list": ["LBL_overnight_h1"],
    "success": (
        "사전등록(변경 금지, metric=money_pair): k=10 에서 ① 짝 Δ 평균 ≥ +0.10%p ② paired t ≥ 2 "
        "③ 앞/뒤 절반 Δ 부호 동일 → '알파(익일시가 라벨 우위)'로 기록하고 다음은 champion_promote "
        "--require-expectancy dry-run. ② Δ<+0.10%p 또는 halves 부호 불일치 → '라벨-청산 정합 효과'로 "
        "기록하고 라벨 축을 돈 근거와 함께 닫는다(이 경우 CG575 의 신호는 배포 함의 없음). "
        "③ rc≠0·판정불가 → 실행실패(노이즈 아님). "
        "⚠ 알려진 측정 한계: fillable_topk_expectancy 의 paired_stats 는 키가 날짜(str)일 때 fold 를 0 으로 "
        "합쳐 '폴드별 승률'이 1/1 로 퇴화한다(CG575 에서 실측) → 이 항목은 폴드 조건 대신 halves 부호로 판정한다."
    ),
    "expected": (
        "라벨 축의 마지막 질문(지평 정합 vs 알파)을 돈으로 분리한다. 알파면 다음 밤은 k 격자 + 자본 제약"
        "(24.7만원) 시뮬레이션 + champion_promote dry-run 경로, 정합 효과면 라벨 축을 완전히 닫고 "
        "인트라데이(12-09)·패널 v7(12-14) 대기로 전환."
    ),
    "cost": "3 arm × 5폴드 × 5시드 + 돈 지표 2회 ≈ 10분",
    "est_minutes": 25,
    "depends_on": ["CG575"],
    "created_at": "2026-11-30T01:26:00+09:00",
    "note": (
        "2026-11-30 01:2x 엔지니어 자율 신설(CG575 후속, 규칙: 신호가 있으면 그 설정을 다음 실험의 대조군으로). "
        "CG575 는 metric=money_pair 파서·판정기를 이 틱에 신설해 판정했다(구동기 parse_money_pair/judge_money_pair)."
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
    b["updated"] = "2026-11-30T01:26:00+09:00"
    with open(P, "w", encoding="utf-8") as f:
        json.dump(b, f, ensure_ascii=False, indent=2)
    print(f"등록: {ITEM['id']} (총 {len(items)}건)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
