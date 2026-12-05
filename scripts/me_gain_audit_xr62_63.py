import json, pickle
base='/app/app/models/champion/'
fn=json.load(open(base+'feature_names.json'))
names=fn if isinstance(fn,list) else fn.get('features') or list(fn)
m=pickle.load(open(base+'xgboost_model.pkl','rb'))
score=m['model'].get_score(importance_type='gain')   # keys f0..f198
tot=sum(score.values()) or 1.0
named={}
for k,v in score.items():
    try:
        i=int(k[1:])
    except ValueError:
        continue
    named[names[i] if 0 <= i < len(names) else k]=v
def share(pred):
    return sum(v for k,v in named.items() if pred(k))/tot
ev=[k for k in named if k.startswith('event_')]
print('model features with gain:', len(named), '/', len(names))
print('event_* present:', len(ev), '/', sum(1 for n in names if n.startswith('event_')))
print('GAIN share event_*: %.4f' % share(lambda k: k.startswith('event_')))
print('GAIN share ppi_yoy: %.4f' % share(lambda k: k=='ppi_yoy'))
print('GAIN share cpi_yoy: %.4f' % share(lambda k: k=='cpi_yoy'))
top=sorted(named.items(), key=lambda x:-x[1])[:12]
print('top12:', [(k, round(v/tot,4)) for k,v in top])
zero=[n for n in names if n not in named]
print('zero-gain:', len(zero), 'of', len(names))
