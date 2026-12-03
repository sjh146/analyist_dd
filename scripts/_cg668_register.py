#!/usr/bin/env python3
"""CG668 백로그 등록 — 2026-12-04 07:1x 엔지니어 자율(장외 틱).

잔차 재순위(CG593) 재측정 + 정적 품질 1피처 대조 + 지평 곡선 + id×resid 2×2 게이트.
결론: 잔차 재순위·분면 게이트 모두 기각, 지평 곡선은 CG487/CG218 재확인(h1≈0).
"""
import json

PATH = "docs/QUANT_MODEL_BACKLOG.json"
d = json.load(open(PATH, encoding="utf-8"))
ids = {i["id"] for i in d["items"]}
assert "CG668" not in ids, "이미 등록됨"

item = {
    "id": "CG668",
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": False,
    "status": "done",
    "priority": 2,
    "title": "[돈·분해 재측정] 잔차 재순위·정적 품질 1피처·보유지평 곡선을 같은 255세션 덤프에서 다시 잰다 — 라이브 h1 경로의 모델 엣지는 0인가",
    "hypothesis": "CG592 가 배포 arm AUC 의 91%를 '정적 종목 정체성(id)'으로 분해했고 CG593/594 는 86세션에서 'id도 잔차도 돈이 없다'고 닫았다. 그 결론이 창 특이적인지 확인하고, 같은 덤프에서 (a) 잔차 재순위 (b) 정적 품질 1피처(quality_roa/quality_score) (c) 청산 지평 h1/h5/h10/h20 (d) id×resid 2×2 분면 게이트를 돈으로 잰다.",
    "counterfactual": "같은 덤프·같은 세션의 원점수 랭킹(CG668_mfull) + 같은 세션 체결가능 풀평균(널) — 모델 재학습 없음, 랭킹만 교체",
    "command": "docker exec stock_xgboost_ml sh -c 'cd /app && python scripts/_cg668_resid_rank.py --in /app/reports/overnight/cg660_arm.jsonl --out-prefix /app/reports/overnight/cg668 --warmup 20 --min-history 5 && python scripts/_cg668_static_quality.py --panel /app/app/models/wf/panel_prod200_v6o_mh.npz --dump /app/reports/overnight/cg660_arm.jsonl --out-prefix /app/reports/overnight/cg668q --features quality_roa,quality_score && python scripts/_cg668_quadrant.py --in /app/reports/overnight/cg660_arm.jsonl --out-prefix /app/reports/overnight/cg668q4 && python scripts/fillable_topk_expectancy.py --arm-jsonl /app/reports/overnight/cg668_resid.jsonl --arm-tag CG668_resid --control-jsonl /app/reports/overnight/cg668_full.jsonl --control-tag CG668_full --k 5,10 --exit close_h --horizon 5 --min-value 5e9 --max-day-chg 25 --json-out /app/reports/overnight/cg668_money.json'",
    "success": "사전등록: (a) 잔차 Δ(잔차−원점수) ≥ +0.1%p & t≥2 면 잔차 축 재개, 미달이면 기각. (b) 정적 품질 1피처가 원점수를 이기면(Δ≤−0.1 & t≤−2) 복잡도 축소 검토. (c) 지평 곡선은 방향만 기록(중첩 t 주의). (d) 분면 게이트는 h1 실경로에서 Δ≥+0.1 & t≥2 일 때만 후보.",
    "result": {
        "dump": "/app/reports/overnight/cg660_arm.jsonl (CG660 교차항 arm, 5폴드, 200종목, 50,009행, 2025-10-22~2026-11-17)",
        "protocol": "entry close · exit close_h · 수수료 왕복 0.21%p · min-value 5e9 · max-day-chg 25 · 상한가 제외 ON",
        "a_resid_vs_full_139s": {"k5": {"resid": -0.595, "full": 0.213, "delta": -0.809, "t": -1.83, "pos_neg": "61/78"},
                                  "k10": {"resid": -0.578, "full": -0.170, "delta": -0.407, "t": -1.20, "pos_neg": "53/86"},
                                  "pool": -0.857, "resid_vs_pool": {"k5": 0.262, "k5_t": 0.66, "k10": 0.280, "k10_t": 0.96}},
        "b_static_quality_vs_model_255s": {"quality_roa": {"k5": -0.669, "model": 0.660, "delta": -1.329, "t": -3.47, "vs_pool": -0.172, "vs_pool_t": -0.63},
                                           "quality_score": {"k5": 0.164, "model": 0.660, "delta": -0.496, "t": -1.09, "vs_pool": 0.661, "vs_pool_t": 2.20,
                                                             "k10": -0.016, "k10_delta": -0.311, "k10_t": -1.12, "vs_pool_k10": 0.481, "vs_pool_k10_t": 2.46},
                                           "pool": -0.497},
        "c_horizon_curve_255s_model_top5": {"h1": {"abs": -0.076, "d_vs_pool": 0.213, "t": 1.72},
                                            "h5": {"abs": 0.660, "d_vs_pool": 1.157},
                                            "h10": {"abs": 0.740, "d_vs_pool": 1.691, "t": 3.98},
                                            "h20": {"abs": 0.863, "d_vs_pool": 1.516, "t": 2.56}},
        "d_quadrant_155s_k5_close_h": {"hi_hi": {"abs": 0.189, "pool": -0.384, "d": 0.573, "t": 1.93},
                                       "hi_lo": {"abs": -0.553, "pool": -1.245, "d": 0.693, "t": 2.19},
                                       "lo_hi": {"abs": -0.324, "pool": -0.819, "d": 0.495, "t": 2.56},
                                       "lo_lo": {"abs": -1.232, "pool": -1.611, "d": 0.379, "t": 1.66}},
        "d2_gate_h1_next_open": {"arm_nolo": -0.058, "full": 0.004, "delta": -0.004, "t": -0.53, "pos_neg": "1/1/153", "note": "상위 5 종목 구성이 155세션 중 2세션만 달라짐 — 모델 top-k 가 이미 lo_lo 를 거의 뽑지 않는다"}
    },
    "verdict": "기각(잔차 재순위·분면 게이트) / 재확인(지평 곡선·품질 대조). 잔차 재순위는 원점수 대비 k5 −0.81%p(t−1.83)로 열등, 분면 게이트는 h1 Δ−0.004(t−0.53)로 무효. 정적 품질 1피처는 모델 엣지의 약 절반(quality_score +0.66 vs 모델 +1.16 vs 풀)이고 모델 우위 +0.50%p 는 t 1.09 로 유의하지 않다. h1 실경로(entry close→exit next_open) top-5 절대 순기대 +0.004%p(155세션) = 0.",
    "note": "2026-12-04 07:2x~08:2x 엔지니어 자율(장외 틱·실행가능 pending 0건). 왜 다시 쟀나: CG593/594 는 86세션(07-13~11-17)·수수료 0.40%p·exit next_open 창에서 'id·잔차 모두 돈 없음'으로 닫았는데, 그 결론이 라이브 판본(11-27 교체)과 다른 덤프·창을 쓴 것이라 이월 위험이 있었다. 이번 창(139/155/255세션·0.21%p·close_h)에서는 원점수 k5 가 풀을 +1.07%p 이기고 잔차는 이기지 못한다 — 즉 '정체성 성분이 돈을 만든다'는 반대 방향의 증거가 나왔다. 두 측정은 창·수수료·청산이 달라 직접비교 금지. 다만 AUC 우위의 원천(CG592)과 돈 우위의 원천이 같은 방향(id)이라는 점은 일관된다. ⚠ 선행 CG593 의 '잔차 축 종결'은 유지한다(이번에도 Δ<0). 다음: 정체성/잔차/분면 축은 닫고 데이터 축(12-09 인트라데이·12-14 v7)으로만 간다 — 억지 신규 pending 을 만들지 않는다(중복·낭비 금지, 헌장 §3-A). 재현 산출: /app/reports/overnight/cg668*{,_money}.json, cg668q4_*.",
    "est_minutes": 20,
    "metric": "fillable_topk_expectancy",
}
d["items"].append(item)
d["updated"] = "2026-12-04T07:16:00+09:00"
json.dump(d, open(PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("OK", item["id"], "items:", len(d["items"]))
