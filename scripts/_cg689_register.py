#!/usr/bin/env python3
"""CG689 등록 — 조정 축 짝 Δ 인구조사(종결 근거) + 다음 레버 판정.

근거: 2026-12-06 04:1x 엔지니어 실측 (scripts/_cg689_paired_delta_census.py).
  원장 597행 · 짝 Δ 보유 arm 38개(17실험) · Δ 평균 +0.0029 · 중앙 +0.0009 · p10 −0.0107 · p90 +0.0168
  · 양(+) 55.3% · ≥+0.02 2개(둘 다 CG572 → CG529 유니버스 아티팩트로 종결) · ≤−0.02 0개.
해석: 같은 설정 공간의 추가 탐색은 기대 Δ≈0. 스코어보드 25사이클 무개선은 노력 부족이 아니라 구조다.
"""
import json
import os
import sys

PATH = "docs/QUANT_MODEL_BACKLOG.json"

ITEM = {
    "id": "CG689",
    "status": "pending",
    "priority": 2,
    "kind": "decision",
    "owner": "engineer",
    "affects_model": False,
    "metric": "paired_delta_census",
    "title": "[레버·총량] 조정 축 짝 Δ 전수 인구조사 — 17실험 38arm 의 Δ 분포가 0 중심이면 설정 탐색을 닫고 수집 축으로 전환한다",
    "hypothesis": "지난 25사이클 무개선은 실험 부족이 아니라 설정 공간 자체의 효과 크기가 0 이기 때문이다. "
                  "원장의 모든 '같은 런 짝 Δ'를 모으면 분포가 0 중심(p90 < 사전문턱)일 것이고, "
                  "+0.02 를 넘은 사례는 유니버스 아티팩트뿐일 것이다.",
    "evidence": "2026-12-06 04:1x 실측: 원장 597행 중 짝 Δ 보유 arm 38개(17실험) · Δ 평균 +0.0029 · 중앙 +0.0009 "
                "· p10 −0.0107 · p90 +0.0168 · 양(+) 55.3% · ≥+0.02 2개(최고 CG572 LBL_overnight_h1 +0.0288 → CG529 에서 "
                "150종목 특이로 종결, CG572 HP_d1 +0.0237) · ≤−0.02 0개. 절대 arm 최고는 CG614_rank_q20_h5 0.5694±0.0256(Δ+0.0178, 3/5). "
                "즉 17실험 중 사전문턱을 넘고 유니버스 교차에서 살아남은 것은 0건.",
    "counterfactual": "같은 설정 공간(피처변환·HP·표본가중·라벨) 탐색을 계속 (기대 Δ +0.0029)",
    "success": "사전 등록: 이후 5실험 안에 ① 짝 Δ ≥ +0.02 ② 폴드 5/5 양(+) ③ 다른 유니버스(150u↔200u) 재현 "
               "셋을 모두 만족하는 arm 이 1건 이상 나오면 설정 탐색 유지. 0건이면 조정 축을 최종 종결하고 "
               "수집 데이터 축(CG450 인트라데이·CG677 체결강도)에 자원을 독점 배분한다.",
    "expected": "인구조사 자체는 1분(읽기 전용). 재현 명령은 원장이 커질수록 갱신되므로 월 1회 재실행 가치가 있다.",
    "command": "python3 scripts/_cg689_paired_delta_census.py",
    "est_minutes": 1,
    "artifacts": ["data/reports/cg689_paired_census.json"],
    "note": "2026-12-06 04:1x 엔지니어 자율(장외 틱·실행가능 pending 0건·규칙 4). 이 항목은 AUC 실험이 아니라 "
            "'축 총량 판정'이다 — 판정 규칙(폴드 평균 +0.02)은 그대로 두고 인구 수준에서 재해석한다. "
            "⚠ 백로그 JSON 은 B 영역(게이트웨이 전속) — 이 등록은 working tree 에만 있고 게이트웨이 세션이 커밋해야 한다"
            "(구동기는 디스크를 읽으므로 큐 효력은 즉시).",
    "created_at": "2026-12-06T04:15:00+09:00",
}


def main() -> int:
    d = json.load(open(PATH, encoding="utf-8"))
    items = d["items"] if isinstance(d, dict) and "items" in d else d
    if any(i.get("id") == "CG689" for i in items):
        print("CG689 이미 존재 — 변경 없음")
        return 0
    items.append(ITEM)
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)
    print(f"CG689 등록 완료 — 항목 {len(items)}개, pending {sum(1 for i in items if i.get('status')=='pending')}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
