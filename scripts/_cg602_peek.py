import json

P = '/home/jhshi/analyist_dd/services/xgboost-ml/reports/overnight/cg602_wf.jsonl'
rows = []
for ln in open(P, encoding='utf-8'):
    ln = ln.strip()
    if not ln.startswith('{'):
        continue
    rows.append(json.loads(ln))

per = {r['exp']: r for r in rows}
ctl = per['LS_quant_q30_h5']
ck = sorted(ctl['folds'])
cv = [float(ctl['folds'][k]['mean']) for k in ck]
print('대조군 LS_quant_q30_h5 mean=%.4f std=%.4f folds=%s rows=%d'
      % (ctl['auc_mean'], ctl['auc_std'], [round(x, 4) for x in cv], ctl['n_rows_used']))
res = {}
for e, r in per.items():
    if e == ctl['exp']:
        continue
    fk = sorted(r['folds'])
    fv = [float(r['folds'][k]['mean']) for k in fk]
    d = [a - b for a, b in zip(fv, cv)]
    md = sum(d) / len(d)
    res[e] = md
    print('%-16s mean=%.4f±%.4f Δmean=%+.4f folds=%s 짝Δ=%s 양(+)%d/%d foldwin=%d/%d'
          % (e, r['auc_mean'], r['auc_std'], r['auc_mean'] - ctl['auc_mean'],
             [round(x, 4) for x in fv], [round(x, 4) for x in d],
             sum(1 for x in d if x > 0), len(d),
             sum(1 for a, b in zip(fv, cv) if a > b), len(fv)))
print('weights seen:', {e: (r.get('weight'), [r['folds'][k].get('weight_stats') for k in sorted(r['folds'])[:1]]) for e, r in per.items()})
best = max(res.items(), key=lambda kv: kv[1])
print('최고 후보', best)
