import json

P = '/home/jhshi/analyist_dd/data/reports/model_engineer_ledger.jsonl'
lines = open(P, encoding='utf-8').read().splitlines()
out = []
n = 0
for ln in lines:
    s = ln.strip()
    if not s.startswith('{'):
        out.append(ln)
        continue
    r = json.loads(s)
    if r.get('id') == 'CG602' and r.get('reported') is False:
        r['reported'] = True
        n += 1
        out.append(json.dumps(r, ensure_ascii=False))
    else:
        out.append(ln)
open(P, 'w', encoding='utf-8').write('\n'.join(out) + '\n')
print('reported=True 로 표시한 CG602 기록:', n)
