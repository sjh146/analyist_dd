"""2026-12-02 07-08시 틱 산출: CG637(계측기 검증·완료) / CG638(발행시점 피처 스냅샷·승인 필요) 등록."""
import json
from datetime import datetime, timezone, timedelta

P = "/home/jhshi/analyist_dd/docs/QUANT_MODEL_BACKLOG.json"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST).replace(microsecond=0).isoformat()

d = json.load(open(P))
ids = {i["id"] for i in d["items"]}
assert "CG637" not in ids and "CG638" not in ids, "ID 충돌"

base = {
    "kind": "measurement",
    "owner": "engineer",
    "affects_model": False,
    "attempts": 0,
    "registered": NOW,
    "created_at": NOW,
    "updated_at": NOW,
}

cg637 = dict(base, **{
    "id": "CG637",
    "status": "done",
    "priority": 1,
    "est_minutes": 6,
    "title": "[측정정합성·계측기] 라이브 발행 점수와 오프라인 재계산 점수의 같은 종목 순위상관 ρ≈−0.06 — CG632/CG634 귀속의 계측기가 라이브를 재현하지 못한다",
    "hypothesis": "같은 날짜·같은 종목·같은 모델(pkl·feature_names 동일)로 재계산하면 발행 점수와 순위가 일치(ρ≥0.9)해야 한다. 일치하지 않으면 재계산 기반 라이브 원인귀속(CG632/CG634/CG636)은 계측기 무효다.",
    "command": "docker exec stock_xgboost_ml sh -c 'cd /app && PYTHONPATH=/app OMP_NUM_THREADS=2 timeout 1500 python3 -u scripts/_cg632_live_input_gap.py --only-date 2026-11-27 --n-stocks 60 --dump-scores 1 --out /app/reports/cg635_replay_1127.json' && cd /home/jhshi/analyist_dd && python3 scripts/_cg635_replay_vs_live.py && docker exec stock_xgboost_ml sh -c 'cd /app && PYTHONPATH=/app OMP_NUM_THREADS=2 timeout 900 python3 -u scripts/_cg632_live_input_gap.py --date 2026-11-30 --baseline-date 2026-11-27 --n-stocks 10 --dump-scores 1 --out /app/reports/cg635_datecheck.json' && docker exec stock_xgboost_ml sh -c 'cat /app/reports/cg635_datecheck.json' > data/reports/cg635_datecheck.json && python3 scripts/_cg635_date_sensitivity.py",
    "counterfactual": "같은 날짜(2026-11-27) ml_predictions 발행 confidence (같은 60종목, champ-20261002T024420-0.5513)",
    "success": "같은 종목 순위상관 ρ≥0.9 이고 평균 배율 0.9~1.1 → 재계산이 라이브를 재현(귀속 유효). 미달이면 계측기 무효로 기록하고 발행시점 스냅샷을 선행조건으로 올린다.",
    "result": {
        "verdict": "계측기 무효 — 같은 날짜·같은 종목에서 순위상관 0 (ρ −0.06), 배율 0.45",
        "detail": (
            "2026-11-27 · 60종목(ml_predictions 표본) · champion pkl/feature_names 동일. "
            "재계산 mean 0.0939/p50 0.0695/max 0.3222 vs 발행 mean 0.2088/p50 0.1933/max 0.5325 · "
            "평균배율 0.450 · pearson −0.015 · spearman −0.060 · top10 겹침 4/10 · top20 7/20. "
            "재계산 날짜민감도(10종목, 11-27 vs 11-30) spearman 0.770 · "
            "라이브 날짜안정성(같은 60종목, 11-27 vs 11-30) spearman 0.488 → "
            "두 계열 모두 날짜에 반응하므로 0 상관은 잡음이 아니라 구조 차이다. "
            "11-27 발행 전체: mean 0.2182 · p90 0.4458 · max 0.7582 · ≥0.55 100행."
        ),
        "delta": None,
        "per_exp": None,
        "rc": 0,
    },
    "evidence": [
        "data/reports/cg635_replay_1127.json",
        "data/reports/cg635_replay_vs_live.json",
        "data/reports/cg635_datecheck.json",
        "services/xgboost-ml/reports/cg635_replay_1127.json",
    ],
    "note": (
        "2026-12-02 07:5x 엔지니어 자율(07:07 틱). 계기: pending 0 + 23사이클 무개선 상태에서 "
        "'라이브 점수를 오프라인으로 재현할 수 있는가'가 모든 라이브 원인귀속의 전제인데 검증된 적이 없었다. "
        "도구 수리: scripts/_cg632_live_input_gap.py 에 --dump-scores 추가(종목별 점수 JSON). "
        "한계: 발행시점 피처 스냅샷이 없어 '피처 상태 차이'와 '계산경로 차이'를 분리할 수 없다 — "
        "따라서 CG632·CG634·CG636 의 재계산 기반 수치(p50 0.2019→0.0817 등)는 라이브 점수의 대체물로 쓸 수 없고, "
        "그 항목들의 verdict 는 '입력 결손의 방향'까지만 유효하다. 후속 = CG638(발행시점 스냅샷·승인)."
    ),
})

cg638 = dict(base, **{
    "id": "CG638",
    "status": "needs_setup",
    "priority": 1,
    "est_minutes": 45,
    "title": "[측정정합성·승인] 발행 시점 피처 요약 저장 — 라이브 확률 드리프트 귀속의 유일한 선행(재계산은 ρ≈0 으로 대체 불가)",
    "hypothesis": "발행 시점의 피처 요약(피처별 비영률·p50·p90 + 원천 신선도)을 날짜별로 남기면, 라이브 확률 압축·신호 가뭄을 재계산 없이 피처 기여로 귀속할 수 있다.",
    "command": None,
    "counterfactual": "현행: 발행 시점 피처가 어디에도 남지 않는다(feature_store 0행, FS1). 재계산은 같은 날짜·같은 종목에서 순위상관 ρ −0.06(CG637)으로 라이브를 재현하지 못한다.",
    "success": "① 발행 행·모델·문턱 비트 동일(무회귀) ② 날짜별 feature_snapshot_<date>.json 생성(199피처 × 비영률/p50/p90 + 원천 신선도) ③ 다음 3거래일에 12-01형 압축을 스냅샷만으로 10분 내 귀속",
    "setup_needed": (
        "리뷰보드 승인 필요: 발행 경로에 피처 요약 산출을 추가하는 것은 발행 계약 변경(헌장 §3-B)이다. "
        "승인 시 내가 구현: Predictor.predict 에 env 플래그(FEATURE_SNAPSHOT, 기본 OFF)로 날짜별 1회 누적기를 달고, "
        "run_predictions 종료 시 reports/feature_snapshot_<date>.json 저장(199피처 × {비영률,p50,p90}, "
        "원천별 최신 거래일·행수, n_rows·점수 분포). 발행 행·모델·문턱 불변. 비용 예상 5분/일·약 200KB/일. "
        "검증: 같은 날 재실행 스냅샷 비트 동일 + 발행 행 해시 불변."
    ),
    "note": (
        "2026-12-02 08:0x 엔지니어 자율 신설(CG635·CG636·CG637 후속). 근거 수치: "
        "① 12-01 스냅샷 max 0.3748·≥0.55 0행 vs 11-30 max 0.7240·117행(CG631 증거) "
        "② 재계산 vs 발행 순위상관 ρ −0.06 · 배율 0.45(CG637) → 재계산 귀속 불가 "
        "③ champion 199피처 중 라이브 전 구간 0 인 피처 34개(rank_* 6·krx_total_trading_value·momentum_3_12m·roe/per/pbr 등) "
        "④ 원천 정지: krx_short_selling 11-18부터 ×0.055, event_rolling_features 11-18 정지, news_mention_features 11-26 정지 "
        "(단 event_rolling/news_mention 은 champion 피처목록에 없음 → 라이브 영향 없음). "
        "안 하면: 다음번 확률 압축·신호 가뭄도 '원인 미상'으로 남고, 챔피언 교체 판단은 오프라인 AUC 만 보게 된다."
    ),
})

d["items"].append(cg637)
d["items"].append(cg638)
d["updated_at"] = NOW
d["updated"] = NOW
json.dump(d, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("appended", cg637["id"], cg638["id"], "total items", len(d["items"]))
