import json

recs = {}
for ln in open('/home/jhshi/analyist_dd/data/reports/model_engineer_ledger.jsonl', encoding='utf-8'):
    ln = ln.strip()
    if not ln.startswith('{'):
        continue
    r = json.loads(ln)
    if r.get('id') in ('CG599', 'CG600') and r.get('ts', '') > '2026-11-30T19':
        recs.setdefault((r['id'], r['ts']), r)

a = recs[('CG599', '2026-11-30T20:14:39+09:00')].get('parsed') or {}
b = recs[('CG600', '2026-11-30T21:07:59+09:00')].get('parsed') or {}


def strip(d):
    return {k: v for k, v in d.items() if k != 'summary_mtime'}


sa, sb = strip(a), strip(b)
print('keys equal:', sa.keys() == sb.keys())
print('only in CG599:', sorted(set(sa) - set(sb))[:10])
print('only in CG600:', sorted(set(sb) - set(sa))[:10])
diff = [k for k in sa if k in sb and json.dumps(sa[k], sort_keys=True, default=str) != json.dumps(sb[k], sort_keys=True, default=str)]
print('differing keys:', diff[:12])
print('identical:', json.dumps(sa, sort_keys=True, default=str) == json.dumps(sb, sort_keys=True, default=str))
