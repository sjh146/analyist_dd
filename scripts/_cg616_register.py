#!/usr/bin/env python3
"""CG616 등록 — rank×q20 조정 축의 '돈' 종결 (2026-12-01 장외 자율 틱).

배경: CG614(0.5694±0.0256, 짝Δ+0.0178)·CG615(0.5636±0.0786, 짝Δ+0.0141)는 둘 다
사전문턱 +0.02 미달 = AUC 노이즈였다. 그런데 이 역할의 최우선 규칙은 '실험은 돈 지표로
측정한다'이므로, 축을 닫기 전에 같은 덤프(cg615_preds.jsonl)로 체결가능 순기대를 재야 한다.
"""
import json
import datetime

P = "docs/QUANT_MODEL_BACKLOG.json"
b = json.load(open(P, encoding="utf-8"))
items = b["items"]
if any(i.get("id") == "CG616" for i in items):
    print("already present")
    raise SystemExit(0)

item = {
    "id": "CG616",
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": False,
    "priority": 2,
    "status": "done",
    "metric": "money_expectancy",
    "title": ("[모델 목표·돈 종결] rank×q20 결합이 '돈'에서도 대조군을 이기는가 — CG615 같은 덤프로 "
              "체결가능 순기대(k3/5/10 · h5 · 비중첩 + 겹침보정)"),
    "hypothesis": ("CG614/CG615 의 AUC 짝Δ(+0.0178 / +0.0141)는 사전문턱 +0.02 미달(노이즈)이다. "
                   "AUC 가 노이즈여도 돈이 다를 수 있으므로, 축을 닫으려면 같은 덤프에서 체결가능 "
                   "순기대가 대조군(TR_rank_h5)과 등록 기준선(LS_quant_q30_h5)을 이기는지 봐야 한다."),
    "counterfactual": ("TR_rank_h5(같은 런·같은 폴드의 raw 피처 셀) + LS_quant_q30_h5(등록 기준선 arm) "
                       "+ 널 기준선=세션 풀평균(무작위 k 기대)"),
    "command": ("docker exec stock_xgboost_ml sh -c 'cd /app && export PYTHONPATH=/app && "
                "python -u scripts/fillable_topk_expectancy.py --arm-jsonl /app/reports/overnight/cg615_preds.jsonl "
                "--arm-tag CG614_rank_q20_h5 --control-jsonl /app/reports/overnight/cg615_preds.jsonl "
                "--control-tag TR_rank_h5 --k 3,5,10 --horizon 5 --stride 5 --exit close_h --entry close "
                "--min-value 1e9 --json-out /app/reports/overnight/cg616_money_vs_rank.json'"),
    "evidence": (
        "실측 2026-12-01 06:1x~06:3x (container UTC-9h). 덤프 = panel_420_asofpatch 30종목/세션 · "
        "230세션(2025-10-13~2026-09-16) · 4 arm × 6,804행 · 수수료 왕복 0.21%p · 상한가/당일+25%/거래대금 10억 필터 ON. "
        "① 비중첩(stride 5, n=50): k3 CG614 1.699% vs TR_rank 1.852% → Δ-0.152(t -0.18) · "
        "k5 0.547 vs 0.872 → Δ-0.325(t -0.48) · k10 -0.053 vs 0.330 → Δ-0.382(t -1.67). "
        "② 겹침보정(stride 1, n=230, block=5): k3 1.298 vs 2.029 → Δ-0.731(t -1.87 · 이동블록 t -1.23 · 폴드양 2/5) · "
        "k5 0.582 vs 1.104 → Δ-0.522(t -1.79 · block t -1.23). "
        "③ 등록 기준선 대조(LS_quant_q30_h5, 비중첩 n=50): k3 Δ+0.991(t 1.14 · block 1.27) · k5 Δ-0.078 · k10 Δ-0.089 "
        "→ k3 의 부호가 대조군 선택으로 뒤집힌다(TR_rank 대비 -0.731, LS_quant 대비 +0.991) = 대조군 아티팩트. "
        "④ 널 기준선(풀평균) +0.194%p/5세션(n=230, t 0.39, 앞뒤 unstable) · 후보풀 중앙값 10종목(min-value 1e9)."),
    "success": ("사전 등록(변경 금지): ① k5 또는 k10 에서 짝Δ(CG614 − TR_rank) ≥ +0.1%p & 짝 t ≥ 2 & 폴드 양 ≥ 3/5 "
                "② 같은 방향이 등록 기준선 대조에서도 유지 ③ 앞/뒤 절반 both > 0 → ①~③ 전부면 'AUC 노이즈인데 돈은 있다'로 "
                "기록하고 배포경로 검토로 넘긴다. 하나라도 미달 → 조정 축(rank×q20)을 AUC·돈 양쪽에서 영구 종결."),
    "result": {
        "verdict": "노이즈 — 조정 축(rank×q20)을 AUC·돈 양쪽에서 종결",
        "detail": (
            "비중첩 k5 Δ-0.325(t -0.48) · k10 Δ-0.382(t -1.67) 로 사전문턱 ①(Δ≥+0.1 & t≥2) 미달. "
            "k3 만 Δ-0.152(대 TR_rank)·+0.991(대 LS_quant)로 대조군에 따라 부호가 뒤집혀 ②도 불성립. "
            "겹침보정 전 표본(n=230)에서도 k3 Δ-0.731(t -1.87) = CG614 가 오히려 뒤진다. "
            "AUC 짝Δ(CG614 +0.0178 → CG615 +0.0141, 폴드 std 0.0071→0.0786) 와 같은 결론: 신호 없음."),
        "k3_nonoverlap": {"arm": 1.699, "ctl_TR_rank": 1.852, "delta": -0.152, "t": -0.18, "n": 50},
        "k5_nonoverlap": {"arm": 0.547, "ctl_TR_rank": 0.872, "delta": -0.325, "t": -0.48, "n": 50},
        "k10_nonoverlap": {"arm": -0.053, "ctl_TR_rank": 0.330, "delta": -0.382, "t": -1.67, "n": 50},
        "k3_overlap": {"arm": 1.298, "ctl_TR_rank": 2.029, "delta": -0.731, "t": -1.87,
                       "block_t": -1.23, "folds_pos": "2/5", "n": 230},
        "vs_registered_baseline": {"k3": {"delta": 0.991, "t": 1.14}, "k5": {"delta": -0.078, "t": -0.12},
                                   "k10": {"delta": -0.089, "t": -0.31}},
        "null_pool": {"mean_pct": 0.194, "t": 0.39, "n": 230, "halves": "unstable", "pool_median": 10},
        "universe_note": ("49종목(asofpatch) 대형주 패널 · min-value 1e9 필터로 세션당 후보 중앙값 10종목 "
                          "→ k10 은 포화. 유니버스를 바꾼 재측정 아님(같은 런·같은 패널)."),
        "artifacts": ["/app/reports/overnight/cg616_money_vs_rank.json",
                      "/app/reports/overnight/cg616_money_vs_base.json",
                      "/app/reports/overnight/cg616_money_overlap.json"],
    },
    "est_minutes": 12,
    "created": "2026-12-01T06:35:00+09:00",
    "reported": True,
}

items.append(item)
b["updated_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")

notes = {
    "CG614": (" | 2026-12-01 06:3x CG616(돈 종결) 반영: 같은 덤프 체결가능 순기대에서 CG614 는 TR_rank_h5 대비 "
              "k5 Δ-0.325(t -0.48) · k10 Δ-0.382(t -1.67) · 겹침보정 k3 Δ-0.731(t -1.87) → AUC 노이즈에 이어 돈도 열위."),
    "CG615": (" | 2026-12-01 06:3x CG616(돈 종결) 반영: 짝Δ +0.0141 은 사전문턱 +0.02 미달(폴드 std 0.0786)이고 "
              "같은 덤프의 체결가능 순기대도 대조군 대비 음수 → 조정 축 영구 종결 근거 확보."),
}
for i in items:
    if i.get("id") in notes:
        i["note"] = (i.get("note", "") + notes[i["id"]])
        notes.pop(i["id"])

with open(P, "w", encoding="utf-8") as f:
    json.dump(b, f, ensure_ascii=False, indent=1)
print("registered CG616 · items", len(items))
