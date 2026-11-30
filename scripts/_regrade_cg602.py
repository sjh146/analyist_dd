import json
import os
import sys

sys.path.insert(0, '/home/jhshi/analyist_dd/scripts')
import model_engineer_cycle as M

SUMM = '/home/jhshi/analyist_dd/services/xgboost-ml/reports/overnight/cg602_wf_summary.json'
backlog = M.load_backlog()
item = None
for it in backlog.get('items', []):
    if it.get('id') == 'CG602':
        item = it
        break
if item is None:
    print('CG602 없음')
    raise SystemExit(2)

print('counterfactual:', (item.get('counterfactual') or '')[:40], '| arm:', item.get('arm'))
parsed = M.parse_by_metric(item, SUMM, 0.0)
if parsed.get('error'):
    print('파서 오류:', parsed['error'])
    raise SystemExit(1)
print('ref:', parsed.get('paired_reference'), '| arms:', list((parsed.get('arms') or {}).keys()))
print('pairs:', json.dumps(parsed.get('pairs') or {}, ensure_ascii=False)[:400])
verdict, detail, delta = M._judge3(M.judge_by_metric(item, parsed))
print('판정:', verdict, '| Δ:', delta)
print('근거:', detail)

if '--dry' in sys.argv:
    print('(dry — 원장·백로그 미변경)')
    raise SystemExit(0)

rec = {
    'ts': M.now_kst().isoformat(timespec='seconds'),
    'id': 'CG602',
    'title': item.get('title'),
    'rc': 0,
    'elapsed_min': 27.6,
    'log': 'data/reports/me_cycle/logs/me_cycle_CG602_20261130-231112.log',
    'metric': item.get('metric'),
    'parsed': parsed,
    'verdict': verdict,
    'detail': detail,
    'reported': False,
    'note': ('판정 수리 — 23:38 원장 기록은 대조군 태그 미인식으로 기준선없음(후보 arm 없음)이었다. '
             '실행은 정상 완주(rc=0, 27.6분, 4 arm×5폴드×5시드, 36,417행)했고 같은 런 짝 Δ 가 '
             '요약 JSON 에 있다. 항목 counterfactual 첫 토큰을 대조군 arm 으로 재등록한 뒤 재판정 '
             '(측정값 변경 없음·재실행 아님).'),
}
if delta is not None:
    rec['delta'] = delta
M.append_ledger(rec)

item['status'] = 'done'
item['result'] = {'verdict': verdict, 'detail': detail, 'delta': delta, 'rc': 0}
item['attempts'] = (item.get('attempts') or []) + [{
    'ts': rec['ts'], 'rc': 0, 'verdict': verdict, 'detail': detail,
    'log': rec['log'], 'elapsed_min': 27.6,
}]
M.save_backlog(backlog) if hasattr(M, 'save_backlog') else None
if not hasattr(M, 'save_backlog'):
    with open('/home/jhshi/analyist_dd/docs/QUANT_MODEL_BACKLOG.json', 'w', encoding='utf-8') as f:
        json.dump(backlog, f, ensure_ascii=False, indent=2)
print('원장 기록 + 백로그 갱신 완료')
