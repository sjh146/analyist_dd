import json

p = 'docs/QUANT_MODEL_BACKLOG.json'
d = json.load(open(p))
items = d['items']
now = '2026-12-01T00:50:00+09:00'


def find(i):
    for it in items:
        if it.get('id') == i:
            return it
    return None


cg603 = find('CG603')
cg603['status'] = 'done'
cg603['updated_at'] = now
cg603['command'] = (
    "docker exec stock_xgboost_ml sh -c \"cd /app && python -u scripts/factor_null_dump.py "
    "--panel /app/app/models/wf/panel_prod200_v6o_mho.npz --out /app/reports/overnight/cg603_factor_po.jsonl "
    "--arms mom20,rev5,lowvol20,rand --seed 7 && for A in mom20 rev5 lowvol20 rand; do python -u "
    "scripts/fillable_topk_expectancy.py --arm-jsonl /app/reports/overnight/cg603_factor_po.jsonl --arm-tag $A "
    "--control-jsonl /app/reports/overnight/cg572_fresh_po.jsonl --control-tag CO_smooth_d1_h5 --k 5,10 "
    "--entry next_open --exit close_h --horizon 5 --min-value 5e9 --json-out /app/reports/overnight/cg603_$A.json; done\""
)
cg603['result'] = {
    'verdict': '노이즈(미확정) — 모델<팩터도 모델>팩터도 검출 안 됨 · 모델 점수=무작위 확인',
    'detail': (
        'prod200_v6o_mho(200종목·2025-08-04~2026-11-17)·h5·익일시가 진입·close_h 청산·50억 하한·수수료 왕복 0.21%p·k=5 · '
        '대조군 CO_smooth_d1_h5(배포가능 arm) −0.976%p/세션. '
        'mom20 Δ−0.550(t−0.81)·vs풀 −0.059(t−0.15) / rev5 Δ+0.559(t1.22; k10 +0.702 t2.10)·vs풀 +0.181(t0.60) / '
        'lowvol20 Δ+1.033(t2.47)·vs풀 +0.804(t3.32) / rand(무정보 널) Δ−0.146(t−0.33)·vs풀 −0.153 → 배관 통제 통과(편향 0). '
        'lowvol20 은 겹침보정(블록5) t1.63(p0.053)·분할 앞 +0.785/뒤 −0.380(unstable)·비중첩 stride5 Δ+0.923(t0.94, n45) '
        '→ 사전문턱(t≥2 & both_positive) 미달.'
    ),
    'delta': 1.0327, 'rc': 0,
    'followups': {'CG604': 'stride5 비중첩 재측정 + control 전량삭제 버그 수리',
                  'CG605': 'panel_995 확장 → k 포화로 판정불가',
                  'CG606': 'h1 라이브 경로 → 베타 축소만',
                  'CG607': '모델 vs 무작위(h1 라이브 경로) → Δ−0.09~−0.14, 무차이'},
}
cg603['note'] = (cg603.get('note', '') +
                 ' || 2026-12-01 00:1x~00:4x 엔지니어 판정(실측, rc=0): factor_null_dump.py 신규 저작·독립 재계산 3/3 MATCH 확인 후 4 arm 채점. '
                 '사전등록 ①(최고 팩터 Δ≥+0.1%p & t≥2)은 명목 t 2.47 이지만 겹침보정 t 1.63 → 미충족, ②도 아님(저변동성 양(+)) → 노이즈로 기록. '
                 '핵심 부산물: rand 널이 대조군과 Δ−0.146(t−0.33) = 짝 비교 배관에 편향 없음, 그리고 배포 arm 이 무작위와 구분되지 않는다(CG607). '
                 '→ 23사이클 무개선의 원인은 조정 부족이 아니라 신호 부재 쪽 증거가 쌓였다(CG592~594 정합).')

new = [
    {
        'id': 'CG604', 'kind': 'measurement_integrity', 'owner': 'engineer', 'priority': 1,
        'status': 'done', 'affects_model': False, 'metric': 'fillable_topk_vs_pool', 'arm': 'CG604_lowvol_s5',
        'title': '[측정수리] stride 채점에서 폴드 구조가 다른 control 이 전량 삭제된다 — 짝을 date 로 잡을 때는 날짜집합으로 걸러야 한다 (저변동성 비중첩 재측정 포함)',
        'hypothesis': 'fillable_topk_expectancy 의 stride 필터가 arm 의 (fold,date) 키를 control 행에 그대로 적용한다. 팩터 arm(fold=0) vs 모델 5폴드 덤프는 pair_mode=date 인데도 control 이 전량 걸러져 Δ=nan 이 된다.',
        'command': ("docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/fillable_topk_expectancy.py "
                    "--arm-jsonl /app/reports/overnight/cg603_factor_po.jsonl --arm-tag lowvol20 "
                    "--control-jsonl /app/reports/overnight/cg572_fresh_po.jsonl --control-tag CO_smooth_d1_h5 "
                    "--k 5,10 --entry next_open --exit close_h --horizon 5 --min-value 5e9 --stride 5 "
                    "--json-out /app/reports/overnight/cg604_lowvol_stride5.json'"),
        'counterfactual': '수리 전 실행: control n=0 · Δ=nan (arm 절대값만 남음)',
        'success': '① stride=1 경로 비트동일(Δ 1.0327 동일 확인) ② stride=5 에서 control n>0 이고 짝 Δ 산출',
        'expected': '비중첩 표본에서 겹침으로 부풀려진 t 를 정직하게 재측정',
        'result': {
            'verdict': '수리 완료 — 비중첩 재측정에서 신호 소멸',
            'detail': ('수리: pair_mode=date 일 때 stride 키를 날짜집합으로 변환해 control 을 거른다(코드 주석에 실측 근거 기록). '
                       'stride=1 비트동일 확인(Δ 1.0327→1.0327). stride=5 실측: lowvol20 k5 +0.451%p vs control −0.673 '
                       '→ Δ+0.923(t0.94, n45) · 분할 앞 +1.338/뒤 −0.407(unstable) → 겹침보정 없이도 t<2.'),
            'rc': 0, 'delta': 0.9232},
        'created_at': now, 'updated_at': now,
    },
    {
        'id': 'CG605', 'kind': 'money_protocol', 'owner': 'engineer', 'priority': 1,
        'status': 'done', 'affects_model': False, 'metric': 'fillable_topk_vs_pool', 'arm': 'CG605_lowvol_995',
        'title': '[검정력 확장] 저변동성 신호를 더 긴 패널(panel_995, 50종목·2024-01~2026-09·640세션)에서 재측정 — h5 비중첩 표본을 2.5배로',
        'hypothesis': 'CG603 의 lowvol20 신호는 비중첩 45~59세션으로 검정력이 부족하다. panel_995 는 세션 640개(비중첩 128)라 +1%p 급 효과는 해상 가능하다.',
        'command': ("docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/factor_null_dump.py --panel /app/app/models/wf/panel_995.npz "
                    "--out /app/reports/overnight/cg605_995_po.jsonl --arms lowvol20,rand --seed 7 && python -u scripts/fillable_topk_expectancy.py "
                    "--arm-jsonl /app/reports/overnight/cg605_995_po.jsonl --arm-tag lowvol20 --control-jsonl /app/reports/overnight/cg605_995_po.jsonl "
                    "--control-tag rand --k 5,10 --entry next_open --exit close_h --horizon 5 --min-value 5e9 --stride 5 "
                    "--json-out /app/reports/overnight/cg605_995_lowvol.json'"),
        'counterfactual': 'rand arm(무정보) + 세션 풀평균',
        'success': 'Δ(top-k − 풀평균) ≥ +0.1%p & t ≥ 2 & 분할 both_positive',
        'expected': '저변동성 효과가 유니버스·기간을 바꿔도 유지되는지',
        'result': {
            'verdict': '판정불가 — k 포화(풀 중앙값 6종목 < k=10)',
            'detail': ('50억 필터 통과 종목이 세션당 중앙 6개뿐이라 k=5 가 풀의 5/6, k=10 은 전체 선택 = top-k 선택 효과를 측정할 수 없다. '
                       '참고값: k5 Δ vs 풀 +0.162(t0.62) · vs rand +0.363(t1.00), n=128. 50종목 패널은 실매매 유니버스(38종목/세션)보다 좁아 '
                       '이 축의 검정력 확장에는 못 쓴다.'),
            'rc': 0, 'delta': 0.162},
        'created_at': now, 'updated_at': now,
    },
    {
        'id': 'CG606', 'kind': 'money_protocol', 'owner': 'engineer', 'priority': 1,
        'status': 'done', 'affects_model': False, 'metric': 'fillable_topk_vs_pool', 'arm': 'CG606_lowvol_h1',
        'title': '[라이브 경로] 저변동성 단독 바스켓을 실매매 실행경로(h1·익일시가 진입·당일 종가 청산)에서 재측정 — 베타 축소인가 엣지인가',
        'hypothesis': 'h5 겹침 때문에 t 가 부풀려져 있다면 h1(stride 1 = 독립표본 293/640세션)에서 같은 방향이 유지되는지로 가른다.',
        'command': ("docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/fillable_topk_expectancy.py "
                    "--arm-jsonl /app/reports/overnight/cg603_factor_po.jsonl --arm-tag lowvol20 "
                    "--control-jsonl /app/reports/overnight/cg603_factor_po.jsonl --control-tag rand --k 5,10 "
                    "--entry next_open --exit same_day --horizon 1 --min-value 5e9 "
                    "--json-out /app/reports/overnight/cg606_prod200_lowvol_h1.json'"),
        'counterfactual': 'rand(무정보) + 세션 풀평균(무작위 k 기대)',
        'success': '절대 순기대 > 0 & Δ ≥ +0.1%p & t ≥ 2 & 분할 both_positive',
        'expected': '저변동성의 이득이 베타 축소뿐이면(CG569) 절대값은 음수로 남는다',
        'result': {
            'verdict': '노이즈 — 베타 축소만, 절대 양(+) 실패(CG569 재확인)',
            'detail': ('prod200 293세션: k5 arm −0.242 vs rand −0.478 → Δ+0.245(t1.71)·vs풀 +0.244(t2.39) 이지만 '
                       '절대값 음수·분할 앞 −0.160/뒤 −0.323(neither). panel_995 640세션: Δ vs 풀 +0.025(t0.59). '
                       '→ 저변동성은 손실을 줄이지만 양(+)을 만들지 못한다.'),
            'rc': 0, 'delta': 0.2435},
        'created_at': now, 'updated_at': now,
    },
    {
        'id': 'CG607', 'kind': 'money_protocol', 'owner': 'engineer', 'priority': 1,
        'status': 'done', 'affects_model': True, 'metric': 'fillable_topk_vs_pool', 'arm': 'CG607_model_vs_rand',
        'title': '[북극성·결정] 배포 arm 점수가 실매매 실행경로(h1 same_day·50억)에서 무작위 선택과 구분되는가 — CG592~594(AUC 91% 정체성) 의 돈 축 확인',
        'hypothesis': 'AUC 0.55 대가 정적 종목 정체성이고 잔차에 돈 엣지가 없다면, 배포 arm 의 top-k 는 무작위 k 와 구분되지 않아야 한다.',
        'command': ("docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/fillable_topk_expectancy.py "
                    "--arm-jsonl /app/reports/overnight/cg572_fresh_po.jsonl --arm-tag CO_smooth_d1_h5 "
                    "--control-jsonl /app/reports/overnight/cg603_factor_po.jsonl --control-tag rand --k 4,5,10 "
                    "--entry next_open --exit same_day --horizon 1 --min-value 5e9 "
                    "--json-out /app/reports/overnight/cg607_model_vs_rand_h1.json'"),
        'counterfactual': 'rand(시드고정 무작위 점수) + 세션 풀평균',
        'success': 'Δ(model−rand) ≥ +0.1%p & t ≥ 2 & 분할 both_positive 이면 모델 우위 인정. Δ ≤ 0 이면 모델 축 종결 근거로 기록.',
        'expected': '무개선 23사이클의 원인이 조정 부족인지 신호 부재인지 결정',
        'result': {
            'verdict': '모델 우위 없음 — 무작위와 구분 안 됨',
            'detail': ('50억 유니버스·225세션·풀 중앙값 21종목: k4 Δ−0.111(t−0.54) · k5 Δ−0.090(t−0.50) · k10 Δ−0.142(t−1.04) 전부 음(−). '
                       'model 절대 −0.612/−0.636/−0.558%p vs 풀 −0.639%p → 배포 arm 점수는 체결가능 유니버스에서 무작위 선택과 통계적으로 같다. '
                       '비필터 구간에서는 k10 Δ+0.289(t2.48) 로 양(+)이지만 50억 하한을 걸면 사라진다(유동성 높은 종목에서 신호 소실).'),
            'rc': 0, 'delta': -0.0901},
        'created_at': now, 'updated_at': now,
    },
    {
        'id': 'CG608', 'kind': 'measurement_power', 'owner': 'engineer', 'priority': 1,
        'status': 'done', 'affects_model': False, 'metric': 'detectable_effect_size',
        'title': '[측정 한계] 돈 게이트의 사전문턱 +0.1%p 는 현 표본 설계로 원리적으로 해상 불가 — 필요한 독립세션 수 계산',
        'hypothesis': '세션당 짝 Δ 의 표준편차가 2~6%p 인데 사전문턱이 +0.1%p 다. t=2 검정에 필요한 독립세션 n=(2·sd/Δ)^2 을 실측 sd 로 계산하면 수천~수만 세션 = 수십 년치 데이터다.',
        'command': 'python3 scripts/gate_power_calc.py  (실측 sd 로 필요 세션수 계산 — 2026-12-01 신규)',
        'counterfactual': '현행 게이트: Δ ≥ +0.1%p & t ≥ 2 & 분할 both_positive',
        'success': '계산 결과를 문서화하고, 문턱을 효과크기와 함께 재설계할 근거를 리뷰보드에 올린다',
        'expected': '23사이클 연속 미달이 실력 문제인지 측정 설계 문제인지 구분',
        'result': {
            'verdict': '측정 한계 확인 — +0.1%p 문턱은 해상 불가',
            'detail': ('실측 sd 로 t=2 해상에 필요한 독립세션: h1 same_day(sd 2.0~3.1)에서 +0.1%p → 1,658~3,814세션(보유 225~293) · '
                       'h5 비중첩(sd 5.8~6.6)에서 +0.1%p → 13,605~17,370세션(보유 45) · 같은 h5 에서 +1.0%p → 136~174세션. '
                       '즉 +0.1%p 급 효과는 현재 데이터로 검출 불가이고, 검출 가능한 최소 효과는 h1 ≈+0.4%p · h5(비중첩) ≈+2.0%p 다. '
                       '23사이클 미달은 이 설계에서 예정된 결과다.'),
            'rc': 0},
        'created_at': now, 'updated_at': now,
    },
]

have = {it.get('id') for it in items}
for it in new:
    if it['id'] in have:
        find(it['id']).update(it)
    else:
        items.append(it)
d['updated_at'] = now
d['updated'] = now
json.dump(d, open(p, 'w'), ensure_ascii=False, indent=1)
print('items', len(items), '| cg603', find('CG603')['status'], '| new', [x['id'] for x in new])
