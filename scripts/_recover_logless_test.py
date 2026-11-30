import contextlib
import io
import os
import sys

sys.path.insert(0, '/home/jhshi/analyist_dd/scripts')
import model_engineer_cycle as M

backlog = M.load_backlog()
item = None
for it in backlog.get('items', []):
    if it.get('id') == 'CG600':
        item = dict(it, status='pending')
        break
if item is None:
    print('CG600 항목 없음 — 테스트 불가')
    raise SystemExit(2)

before = sum(1 for r in M.load_ledger() if r.get('id') == 'CG600')
real_logs = [n for n in os.listdir(M.LOGDIR) if n.startswith('me_cycle_CG600_')]
print('CG600 실행 로그 개수(실측):', len(real_logs))

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    out = M.recover_unrecorded({'items': [item]}, dry_run=True)
after = sum(1 for r in M.load_ledger() if r.get('id') == 'CG600')

ok_block = (out == [] and len(real_logs) == 0)
ok_ledger = (before == after)
print('복구 결과:', out)
print('원장 CG600 기록 수 before/after:', before, after)
print('PASS' if (ok_block and ok_ledger) else 'FAIL',
      '| 로그없음차단=%s 원장불변=%s' % (ok_block, ok_ledger))
