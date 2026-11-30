import json

P = '/home/jhshi/analyist_dd/docs/QUANT_MODEL_BACKLOG.json'
b = json.load(open(P, encoding='utf-8'))
items = b['items']
if any(i.get('id') == 'CG603' for i in items):
    print('CG603 이미 존재 — 중단')
    raise SystemExit(0)

items.append({
    "id": "CG603",
    "kind": "money_protocol",
    "owner": "engineer",
    "priority": 1,
    "status": "needs_setup",
    "affects_model": False,
    "metric": "fillable_topk_vs_pool",
    "arm": "CG603_mom20",
    "title": "[돈 지표·널 대조] 모델이 단순 팩터를 이기는가 — 5일 반전·20일 모멘텀·20일 저변동성·무작위 4개 널 arm vs 배포 arm(CO_smooth_d1_h5), 같은 창·같은 체결필터·같은 청산",
    "hypothesis": "CG592~594 실측: 배포 arm AUC 의 91%가 정적 종목 정체성이고 잔차·정체성 어느 쪽도 돈 엣지가 없다(둘 다 널 대비 t<1.7, 절대 음수). 그렇다면 '모델 점수' 자체가 3개 문장짜리 팩터보다 나은지 한 번도 재본 적이 없다 — 이 비교는 23사이클 무개선의 원인이 '조정 부족'이 아니라 '신호 부재'인지 판정한다.",
    "command": "docker exec stock_xgboost_ml sh -c \"cd /app && OMP_NUM_THREADS=2 timeout 2400 python -u scripts/factor_null_dump.py --panel /app/app/models/wf/panel_prod200_v6o_mho.npz --out /app/reports/overnight/cg603_factor_po.jsonl --arms mom20,rev5,lowvol20,rand --seed 7 && OMP_NUM_THREADS=2 timeout 1800 python -u scripts/fillable_topk_expectancy.py --arm-jsonl /app/reports/overnight/cg603_factor_po.jsonl --arm-tag mom20 --control-jsonl /app/reports/overnight/cg572_fresh_po.jsonl --control-tag CO_smooth_d1_h5 --k 5 --entry close --exit next_open --horizon 5 --min-value 5e9 --fee-buy 0.001 --fee-sell 0.001 --tax-sell 0.002 --json-out /app/reports/overnight/cg603_money.json\"",
    "counterfactual": "CO_smooth_d1_h5 (같은 창·같은 체결필터·같은 청산의 배포 가능 arm, 덤프 cg572_fresh_po.jsonl) + 그날 체결가능 풀평균(무작위 k 기대)",
    "success": "사전 등록: ① 4개 팩터 arm 중 최고의 Δ(vs 배포 arm) ≥ +0.1%p & t ≥ 2 이면 '모델 < 단순 팩터' — 모델 축을 접고 팩터 경로로 전환 제안(승인 대상) ② 모든 팩터 arm 이 배포 arm 대비 Δ ≤ 0 이고 널(풀평균)도 못 넘으면 '모델 우위' 기록 ③ rc≠0 → 실행실패",
    "expected": "23사이클 무개선이 '조정 축 소진'인지 '신호 부재'인지 결정급 증거를 만든다. 결과가 ②면 다음은 데이터 축(인트라데이 12-09·패널 v7 12-14)뿐이고, ①이면 ML 학습 축을 닫고 팩터 스택으로 이동한다.",
    "cost": "팩터 덤프 생성(패널 재사용·학습 0) + 재채점 ≈ 10분",
    "est_minutes": 15,
    "created_at": "2026-11-30T23:58:00+09:00",
    "setup_needed": "scripts/factor_null_dump.py 저작 필요(엔지니어 소유 scripts/). panel npz 의 price/open 으로 (date,code,score) jsonl 을 arm 별로 쓰고, 기존 fillable_topk_expectancy 가 읽는 스키마(exp·fold·date·code·y_pred·fwd_ret)에 맞춘다. 반전=-(price/price.shift5-1) · 모멘텀=price/price.shift20-1 · 저변동성=-std(ret20) · 무작위=시드 고정 난수. 작성·검증 후 pending 승격.",
    "note": "2026-11-30 23:5x 엔지니어 자율(CG602 표본가중 축 종결 후 · 실행가능 pending 0건 · 규칙 4). 조정 축이 전부 닫혀(상한 +0.011) 남은 질문은 '모델이 팩터보다 나은가' 하나다. 이 항목은 승격 아님 — 측정·판정 전용."
})
json.dump(b, open(P, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
print('CG603 등록(needs_setup) · 총', len(items))
