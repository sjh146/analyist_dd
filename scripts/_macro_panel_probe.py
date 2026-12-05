import numpy as np, collections
p=np.load('/app/app/models/wf/panel_prod200_v6o_mho.npz', allow_pickle=True)
names=[str(x) for x in p['feature_names']]
dates=p['dates']; codes=p['codes']
X=p['X']
print('X',X.shape,'dates',len(set(dates)),'codes',len(set(codes)))
for f in ('ppi_yoy','cpi_yoy','yield_spread','interest_rate','fx_usd_krw'):
    if f not in names:
        print(f,'MISSING'); continue
    j=names.index(f)
    col=X[:,j]
    # 날짜별 첫 값
    bydate={}
    for d,v in zip(dates,col):
        bydate.setdefault(str(d),float(v))
    ds=sorted(bydate)
    seq=[bydate[d] for d in ds]
    uniq=sorted(set(round(v,6) for v in seq))
    last=[(d,round(bydate[d],4)) for d in ds[-8:]]
    print('%-14s uniq=%d nnz=%.3f last8=%s' % (f,len(uniq),(col!=0).mean(),last))
