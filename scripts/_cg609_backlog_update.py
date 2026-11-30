import json

p = 'docs/QUANT_MODEL_BACKLOG.json'
d = json.load(open(p))
now = '2026-12-01T01:05:00+09:00'
items = d['items']
item = {
    'id': 'CG609', 'kind': 'money_protocol', 'owner': 'engineer', 'priority': 1,
    'status': 'done', 'affects_model': True, 'metric': 'fillable_topk_vs_pool', 'arm': 'CG609_model_vs_rand_k123',
    'title': '[라이브 크기] 실매매는 하루 1~5건인데 검정은 k=4~10 이었다 — k=1·2·3 에서 배포 arm 이 무작위를 이기는가',
    'hypothesis': '모델 엣지가 상위 소수 종목에만 있으면 큰 k 에서 희석된다. 라이브 config 는 하루 5건 한도·실제 체결 1~3건이라 k=1~3 이 실제 소비 정책이다.',
    'command': ("docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/fillable_topk_expectancy.py "
                "--arm-jsonl /app/reports/overnight/cg572_fresh_po.jsonl --arm-tag CO_smooth_d1_h5 "
                "--control-jsonl /app/reports/overnight/cg603_factor_po.jsonl --control-tag rand --k 1,2,3 "
                "--entry next_open --exit same_day --horizon 1 --min-value 5e9 "
                "--json-out /app/reports/overnight/cg609_model_vs_rand_k123.json'"),
    'counterfactual': 'rand(시드고정 무작위 점수) + 세션 풀평균',
    'success': 'Δ(model−rand) ≥ +0.1%p & t ≥ 2 이면 실소비 크기에서 모델 우위 인정',
    'expected': 'k 를 라이브 크기로 줄였을 때 신호가 살아나는지',
    'result': {
        'verdict': '노이즈 — k=1~3 전부 양(+)이지만 t<1.1, 절대값은 음수',
        'detail': ('50억·225세션·h1 same_day: k1 Δ(m−rand)+0.238(t0.67)·vs풀 +0.142(t0.58) / k2 +0.020(0.08)·+0.046(0.28) / '
                   'k3 +0.114(0.46)·+0.159(t1.07). 절대 순기대는 k1 −0.498 · k2 −0.594 · k3 −0.481%p 로 전부 음수. '
                   '→ CG607 결론(모델≈무작위)은 k 를 라이브 크기로 줄여도 유지된다.'),
        'rc': 0, 'delta': 0.238},
    'created_at': now, 'updated_at': now,
}
ids = {it.get('id') for it in items}
if 'CG609' in ids:
    for it in items:
        if it.get('id') == 'CG609':
            it.clear()
            it.update(item)
else:
    items.append(item)
d['updated_at'] = now
d['updated'] = now
json.dump(d, open(p, 'w'), ensure_ascii=False, indent=1)
print('ok', len(items))
