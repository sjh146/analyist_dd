#!/usr/bin/env python3
"""CG597 결과 기록 + CG350 근거 보강 + CG598 신설 (2026-11-30 17:5x).

실측(이번 틱):
  · CG597 (metric_audit_pair, 5폴드 프로토콜, 청크 격자): 폴드 [0.4468, 0.5146] 평균 0.4807
    ±0.0339 · 풀링 0.496 · 순기대 -0.2986%p/세션(t -1.61) · 113세션/1771거래 ·
    양(+)세션 37.2% · 앞 -0.2375/뒤 -0.3586(neither)
    → 창은 2026-01-28~03-23 / 03-31~05-20 = **학습(07-03~10-01) 이전** 창이다(청크 격자가
      학습 종료를 가로지르는 마지막 창을 버려서). 즉 이 값은 '역방향 외삽'이지 배포 기간 성적이 아니다.
  · post_train + 부분창 절단(5폴드): 폴드 [0.5919, 0.5503, 0.5719, 0.4225, 0.5289] 평균 0.5331
    ±0.0592(폴드당 2날짜·총 10날짜 800행) — purгe 이 창 길이를 먹어 표본이 얇다.
  · post_train + 절단 + folds=2/dates-per-fold=15: 폴드 [0.5767(10-02~10-23), 0.4843(11-02~11-19)]
    평균 0.5305 ±0.0462 · 풀링 0.5072 · 28날짜 2240행 → 최근 폴드가 0.5 미만.
"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, "/home/jhshi/analyist_dd/scripts")
import model_engineer_cycle as mec  # noqa: E402

b = json.load(open(mec.BACKLOG, encoding="utf-8"))
items = {it["id"]: it for it in b["items"]}
now = mec.now_kst().isoformat(timespec="seconds")

it = items["CG597"]
it["status"] = "done"
it["result"] = {
    "verdict": "측정정합 갱신 — 배포 챔피언 돈 증거 재측정(여전히 음수·AUC<0.5)",
    "detail": (
        "폴드 [0.4468, 0.5146] 평균 0.4807±0.0339(2/5폴드 평가, 풀링 0.496) · "
        "순기대 -0.2986%p/세션(t -1.61) · 113세션/1771거래 · 양세션 37.2% · 앞 -0.2375/뒤 -0.3586(neither). "
        "이전 인용값(0.4742/-0.3431) 대비 Δ+0.0065/Δ+0.0445 — 방향은 소폭 개선이나 둘 다 음수·미달. "
        "⚠ 이 창들은 학습(2026-07-03~10-01) **이전**(01-28~05-20)이다 — 청크 격자가 학습구간을 "
        "가로지르는 창을 버리기 때문. 배포 기간 성적은 아래 전방(post_train) 측정이 답이다."
    ),
    "delta": None,
    "per_exp": None,
    "rc": 0,
}
it["outcome"] = it["result"]["detail"]
it["finished_at"] = "2026-11-30T17:32:23+09:00"
it.setdefault("evidence", "")
it["evidence"] += (
    " | 2026-11-30 17:32 완료(21.6분·rc=0): 청크 5폴드 프로토콜 재채점 → 폴드 [0.4468, 0.5146] "
    "평균 0.4807±0.0339 · 풀링 0.496 · 순기대 -0.2986%p(t -1.61) · 113세션/1771거래 · 37.2% 양세션 · "
    "앞/뒤 -0.2375/-0.3586(neither). 창이 학습 이전(01-28~03-23 / 03-31~05-20)이라 배포 기간 성적이 아님. "
    "| 전방(post_train+절단, 5폴드): [0.5919, 0.5503, 0.5719, 0.4225, 0.5289] 평균 0.5331±0.0592 · 10날짜 800행 "
    "(purge 가 7일 창에서 5일을 먹어 폴드당 2날짜). "
    "| 전방(folds=2, dates-per-fold=15): [0.5767, 0.4843] 평균 0.5305±0.0462 · 풀링 0.5072 · 28날짜 2240행 "
    "→ 최근 폴드(11-02~11-19) 0.4843 < 0.5. "
    "| 비교: 같은 모델·다른 격자(scorecard 2폴드) 0.5169(01-27~05-19). 등록 기준선 0.5406 과 프로토콜이 달라 직접비교 금지."
)

it350 = items.get("CG350")
if it350 is not None:
    it350["note"] = (it350.get("note") or "") + (
        " | 2026-11-30 17:4x 실측(엔지니어·CG597 후속): 학습 이후 창을 실제로 채점해 보니 "
        "post_train+절단(옵션 ON)에서 --folds 5 는 폴드당 창이 7거래일로 쪼개지고 purge(h=5)가 그중 5일을 "
        "먹어 **폴드당 날짜 2개(총 10날짜 800행)** 만 남았다 → 그 격자로는 판정 불가. "
        "--folds 2 + --dates-per-fold 15 로 재실행해야 28날짜 2240행: 폴드 [0.5767(10-02~10-23), "
        "0.4843(11-02~11-19)] 평균 0.5305±0.0462 · 풀링 0.5072. 즉 이 옵션을 기준선 채택할 때 "
        "**폴드 수·창 길이를 함께 규정**(folds≤2 또는 dates-per-fold 하한)하지 않으면 표본이 다시 얇아진다. "
        "부수 실측: 옵션 OFF(현행 청크 격자)로는 배포 챔피언이 학습 **이전** 창(01-28~05-20)에서만 채점되어 "
        "0.4807 을 '배포 성능'으로 오독할 위험이 실재한다."
    )

if "CG598" not in items:
    b["items"].append({
        "id": "CG598",
        "title": "[비정상성] 배포 챔피언의 학습 이후 성능이 절반에서 뒤집힌다 — 10-02~10-23 0.5767 → 11-02~11-19 0.4843",
        "status": "backlog",
        "priority": 2,
        "kind": "hypothesis",
        "owner": "engineer",
        "affects_model": False,
        "metric": "champion_robust",
        "hypothesis": (
            "CG597 후속 실측(2026-11-30): 같은 배포 챔피언을 학습 종료(10-01) 이후 구간에서 2폴드로 나누면 "
            "앞 절반 0.5767 vs 뒤 절반 0.4843(Δ-0.0924)로 부호가 뒤집힌다. 순기대도 앞 -0.2375 / 뒤 -0.3586 "
            "(neither)로 같은 방향. 11-23 승격 모델(199피처)은 10-01 까지 학습했으므로 11월 구간은 순수 전방인데 "
            "그 구간만 0.5 미만이다 — '모델 드리프트'인지 '11월 국면(모멘텀 부호 반전, CG182)'인지 분해가 필요하다."
        ),
        "command": (
            "docker exec stock_xgboost_ml sh -c 'cd /app && OMP_NUM_THREADS=4 timeout 5400 "
            "python -u scripts/champion_robust_eval.py --folds 2 --dates-per-fold 15 --stocks 80 --horizon 5 "
            "--label-kind rel --window-mode post_train --allow-partial-post-train --window-reserve-days 3 "
            "--dump-preds /app/reports/overnight/cg598_preds.jsonl "
            "--out /app/reports/overnight/cg598_posttrain_decomp.json'"
        ),
        "counterfactual": (
            "같은 런의 회귀 직전 28날짜 값(CG597d: 폴드 [0.5767, 0.4843] 평균 0.5305±0.0462 · 2240행) + "
            "세션 풀 평균(hash-null) 기준 순기대 0.0"
        ),
        "success": (
            "사전 등록: ① --dump-preds 로 (폴드·날짜·종목) 예측을 남겨 11월 폴드의 일별 AUC 분포를 확인 "
            "② 11월 폴드 AUC<0.5 의 원인을 피처군별(모멘텀/수급/변동성) 기여 분해로 최소 1개 지목 "
            "③ 그 피처군을 중립화한 arm 이 같은 창에서 폴드 평균 +0.02 이상이고 순기대 앞/뒤 절반 모두 개선일 때만 신호"
        ),
        "evidence": (
            "CG597d 실측(2026-11-30 17:57): folds [0.5767(10-02~10-23, 14날짜), 0.4843(11-02~11-19, 14날짜)] "
            "평균 0.5305±0.0462 · 풀링 0.5072 · 28날짜 2240행. CG597 순기대 -0.2986%p/세션(t -1.61)·113세션."
        ),
        "expected": "11월 하락이 국면(공통)인지 모델(개별)인지 판정 → 재학습 주기·피처 중립화 중 하나로 조치.",
        "cost": "30~40분 1회(학습 이후 날짜가 늘면 반복)",
        "est_minutes": 35,
        "created_at": now,
        "not_before": "2026-12-14T20:00:00+09:00",
        "note": (
            "2026-11-30 17:5x 엔지니어 자율(CG597 후속). status=backlog 인 이유: 지금 표본은 학습 이후 "
            "28날짜(2폴드)뿐이라 '11월만 나쁘다'를 확정할 수 없다 — CG464(panel_v7·12-14) 이후 날짜가 늘면 "
            "pending 으로 승격해 5폴드로 재측정한다. 승격 아님(측정·분해 실험)."
        ),
    })

mec.save_backlog(b)
print("기록 완료:", it["status"], it["result"]["verdict"])
print("pending:", [x["id"] for x in b["items"] if x.get("status") == "pending"])
print("backlog:", [x["id"] for x in b["items"] if x.get("status") == "backlog"])
