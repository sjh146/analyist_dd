"""CG651/CG652/CG653 백로그 등록 + CG638 주석 정정 (1회성, 2026-12-03 06:5x)."""
import json

P = "docs/QUANT_MODEL_BACKLOG.json"
d = json.load(open(P, encoding="utf-8"))
items = d["items"]
ids = {i["id"] for i in items}
ts = "2026-12-03T07:10:00+09:00"

cg651 = {
    "id": "CG651",
    "title": "[측정정합성·계측기 정정] CG637 의 '재계산 ρ −0.06 = 계측기 무효'는 모델 불일치였다 — "
             "12-01 교체 이후 같은 종목 순위상관 ρ 0.9325 재현",
    "status": "done",
    "priority": 1,
    "owner": "engineer",
    "kind": "measurement",
    "affects_model": False,
    "arm": None,
    "metric": None,
    "command": "docker exec stock_xgboost_ml sh -c 'cd /app && PYTHONPATH=/app OMP_NUM_THREADS=2 timeout 900 "
               "python3 -u scripts/_cg632_live_input_gap.py --only-date 2026-12-02 --n-stocks 60 --dump-scores 1 "
               "--out /app/reports/cg651_replay_1202.json' && cd /home/jhshi/analyist_dd && "
               "python3 scripts/_cg651_replay_compare.py 2026-12-02 services/xgboost-ml/reports/cg651_replay_1202.json",
    "counterfactual": "CG637(2026-11-27 · 같은 60종목 · ρ −0.06 · 배율 0.45). 그 시점 라이브 model_version 은 "
                      "champ-20261002T024420(구 모델)이었고 재계산은 champion/ 의 199피처 모델을 로드했다.",
    "success": "ρ ≥ 0.9 이고 배율 0.9~1.1 이면 계측기 유효(귀속 가능) / 미달이면 CG638(발행시점 스냅샷)이 유일 경로.",
    "hypothesis": "11-27 승격은 서빙에 즉시 반영되지 않았고(스테일 가드: loaded_mtime 09-24 vs champion 10-01), "
                  "라이브가 실제로 신 모델로 바뀐 것은 12-01 이다. 따라서 CG637 은 서로 다른 두 모델을 비교했다.",
    "result": {
        "verdict": "계측기 유효 — CG637 판정 정정(계측기 결함 아님 · 모델 불일치)",
        "detail": "같은 60종목·같은 피처경로. 2026-12-02: replay mean 0.0893 vs live 0.0926 · 배율 0.965 · "
                  "pearson 0.9411 · spearman 0.9325 · top10 겹침 9/10 · top20 18/20. "
                  "2026-12-01: 배율 0.953 · spearman 0.7167 · top10 8/10. "
                  "vs 2026-11-27 CG637: ρ −0.06 · 배율 0.45. "
                  "서빙 model_version 경계: 11-30 까지 champ-20261002T024420(mean 0.2231 · max 0.7240), "
                  "12-01 부터 champ-20261127T133054(mean 0.1001 · max 0.3748). "
                  "즉 12-01 확률 붕괴는 모델 교체(199피처)가 주원인이고, 신 모델은 최대 confidence 0.30~0.37 로 "
                  "고정문턱 0.55 에 도달하지 못한다 → 피드는 데이터가 아니라 스케일 때문에 0신호.",
        "rc": 0,
    },
    "evidence": "data/reports/cg651_replay_vs_live_20261201.json · data/reports/cg651_replay_vs_live_20261202.json · "
                "services/xgboost-ml/reports/cg651_replay_120{1,2}.json · ml_predictions(model_version 경계)",
    "created_at": ts,
    "updated_at": ts,
}

cg652 = {
    "id": "CG652",
    "title": "[배포정합·머니] 11-27 교체 챔피언(199피처)이 이전 챔피언(173피처·Sep-24)보다 나은가 — "
             "같은 종목·같은 피처벡터에 두 pkl 을 넣은 짝 비교(12거래일)",
    "status": "done",
    "priority": 1,
    "owner": "engineer",
    "kind": "money_metric",
    "affects_model": False,
    "arm": "CG652_new",
    "metric": "fillable_topk_expectancy",
    "command": "docker exec stock_xgboost_ml sh -c 'cd /app && PYTHONPATH=/app OMP_NUM_THREADS=2 timeout 2400 "
               "python3 -u scripts/_cg652_champion_headtohead.py --date-from 2026-11-17 --date-to 2026-12-02 "
               "--n-stocks 40 --max-dates 12 --out-jsonl /app/reports/overnight/cg652_headtohead.jsonl "
               "--out /app/reports/overnight/cg652_headtohead.json' && docker exec stock_xgboost_ml sh -c "
               "'cd /app && python -u scripts/fillable_topk_expectancy.py --arm-jsonl "
               "/app/reports/overnight/cg652_headtohead.jsonl --arm-tag CG652_new --control-jsonl "
               "/app/reports/overnight/cg652_headtohead.jsonl --control-tag CG652_old --k 3,5 --stride 1 "
               "--entry close --exit next_open --horizon 1 --min-value 5e9 --fee-buy 0.001 --fee-sell 0.001 "
               "--tax-sell 0.002 --json-out /app/reports/overnight/cg652_money.json'",
    "counterfactual": "같은 날짜·같은 40종목의 이전 챔피언 champion_prev_20261127-133054(173피처·Sep-24) + 그날 체결가능 풀평균",
    "success": "사전 등록: k=3·5 각각 Δ(신−구) ≥ +0.5%p & t ≥ 2 → 교체 정당(유지) / Δ ≤ −0.5%p & t ≤ −2 → 롤백 검토 "
                "(챔피언 교체는 사람 승인) / 그 사이 = 노이즈(두 모델 구분 불가).",
    "hypothesis": "11-27 교체에는 OOS 증거가 없었고(CG595) 교체 후 라이브 점수 스케일이 0.55 문턱 아래로 내려갔다. "
                  "신 모델이 구 모델보다 나은지 돈으로 확인한다.",
    "result": {
        "verdict": "노이즈 — 두 챔피언 구분 불가(11세션) · 단 신 모델은 문턱 도달 불가",
        "detail": "12거래일·40종목/일·960행(199 vs 173피처), exit next_open·체결성 ON·수수료 왕복 0.400%p, "
                  "짝 세션 11: k3 신 −0.102 vs 구 +0.932 → Δ−1.034(t −0.93) · k5 신 +1.022 vs 구 +0.973 → "
                  "Δ+0.049(t 0.61) · 그날 풀평균 +0.891%p. 어느 k 도 t≥2 미달 → 우열 판정 불가. "
                  "부수(확정): 신 모델 confidence 최대 0.30~0.37 · 구 모델 0.72~0.79 → 고정문턱 0.55 에서 "
                  "신 모델은 영구 0신호. 다음 = CG653(20세션 확대).",
        "rc": 0,
    },
    "evidence": "services/xgboost-ml/reports/overnight/cg652_headtohead.json · cg652_money.json",
    "created_at": ts,
    "updated_at": ts,
}

cg653 = {
    "id": "CG653",
    "title": "[머니·표본확대] 챔피언 교체 헤드투헤드의 판정력 확보 — 20세션으로 늘려 k3 Δ −1.03(t −0.93)이 "
             "표본부족인지 실제 역행인지 가른다 (CG652 후속)",
    "status": "pending",
    "priority": 2,
    "owner": "engineer",
    "kind": "money_metric",
    "affects_model": False,
    "arm": "CG652_new",
    "metric": "fillable_topk_expectancy",
    "command": "docker exec stock_xgboost_ml sh -c 'cd /app && PYTHONPATH=/app OMP_NUM_THREADS=2 timeout 3000 "
               "python3 -u scripts/_cg652_champion_headtohead.py --date-from 2026-10-20 --date-to 2026-12-02 "
               "--n-stocks 40 --max-dates 20 --out-jsonl /app/reports/overnight/cg653_headtohead20.jsonl "
               "--out /app/reports/overnight/cg653_headtohead20.json' && docker exec stock_xgboost_ml sh -c "
               "'cd /app && python -u scripts/fillable_topk_expectancy.py --arm-jsonl "
               "/app/reports/overnight/cg653_headtohead20.jsonl --arm-tag CG652_new --control-jsonl "
               "/app/reports/overnight/cg653_headtohead20.jsonl --control-tag CG652_old --k 3,5 --stride 1 "
               "--entry close --exit next_open --horizon 1 --min-value 5e9 --fee-buy 0.001 --fee-sell 0.001 "
               "--tax-sell 0.002 --json-out /app/reports/overnight/cg653_money20.json'",
    "counterfactual": "CG652 12거래일·11짝세션(k3 Δ−1.034 t−0.93 · k5 Δ+0.049 t0.61) — 같은 파이프라인·같은 두 pkl",
    "success": "사전 등록: 20세션에서 k=3 또는 k=5 의 Δ(신−구) 가 |Δ| ≥ 0.5%p & |t| ≥ 2 이면 그 부호로 "
                "유지/롤백 검토(롤백은 사람 승인) / 미달이면 '두 챔피언 구분 불가'로 축 종결하고 선택규칙(CG648)으로 넘긴다.",
    "hypothesis": "CG652 의 k3 Δ −1.03 은 11세션·sd 3.3 의 잡음 범위일 수 있다. 표본을 2배로 늘려 부호가 유지되는지 본다.",
    "est_minutes": 30,
    "note": "2026-12-03 07:1x 엔지니어 자율(CG652 후속·규칙 4). 런타임 실측: 40종목×12일 = 4.2분 → 20일 ≈ 7분(+가격조인 1분). "
            "⚠ 이 항목은 AUC 가 아니라 돈 지표 판정이다(교체는 이미 발생한 배포 사실). 승격/롤백은 이 루프가 하지 않는다.",
    "created_at": ts,
    "updated_at": ts,
}

for it in (cg651, cg652, cg653):
    if it["id"] not in ids:
        items.append(it)

# CG638 주석 정정 — '유일한 선행' 전제가 CG651 로 반증됨(계측기 유효).
for it in items:
    if it["id"] == "CG638":
        it["note"] = (it.get("note", "") +
                      " | 2026-12-03 07:1x 엔지니어 정정(CG651): '재계산은 라이브를 재현하지 못한다'는 전제가 "
                      "부분 반증됐다 — 11-27 의 ρ −0.06 은 라이브(구 모델) vs 재계산(신 모델) 불일치였고, "
                      "교체 이후(12-02)는 ρ 0.9325·배율 0.965 로 재현된다. 따라서 CG638 은 '입력 결손 귀속'에는 "
                      "여전히 유용하지만, 라이브 점수 이상의 유일한 경로는 아니다. 승인 우선순위는 CG648(선택규칙)이 더 높다.")

d["updated_at"] = ts
d["updated"] = d.get("updated") or ts
with open(P, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False, indent=1)
print("items:", len(items), "added:", [i["id"] for i in (cg651, cg652, cg653) if i["id"] not in ids])
