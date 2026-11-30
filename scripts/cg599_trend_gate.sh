#!/usr/bin/env bash
# CG599 — 지수 추세 게이트(KOSPI > MA) 가 익일시가 h1 계좌 순기대를 올리는가.
# judged cell: k=5 · KOSPI>MA60 · backfill · 자본 247,000 · 청산 next_open · 왕복 0.21%p
# 진단 셀(사후·판정 아님): no-gate / MA20 / MA120 / k=2·k=3(같은 MA60)
set -u
D=/app/scripts/_cg576_LBL_overnight_h1.jsonl
O=/app/reports/overnight
run() { # tag k gateargs
  docker exec stock_xgboost_ml sh -c "cd /app && python scripts/capital_topk_sim.py \
    --arm-jsonl $D --arm-tag LBL_overnight_h1 --k $2 --entry close --exit next_open \
    --horizon 1 --min-value 5e9 $3 --capitals 247000 --backfill --by-fold \
    --json-out $O/$1.json" 2>/dev/null | grep -E '세션=|B\)'
}
echo "== judged: k5 MA60 =="
run cg599_ma60_k5 5 "--gate-rule index_trend --gate-index KOSPI --gate-index-ma 60"
echo "== diag: k5 no gate =="
run cg599_nogate 5 "--gate-rule none"
echo "== diag: k5 MA20 =="
run cg599_ma20 5 "--gate-rule index_trend --gate-index KOSPI --gate-index-ma 20"
echo "== diag: k5 MA120 =="
run cg599_ma120_k5 5 "--gate-rule index_trend --gate-index KOSPI --gate-index-ma 120"
echo "== diag: k2 MA60 =="
run cg599_ma60_k2 2 "--gate-rule index_trend --gate-index KOSPI --gate-index-ma 60"
echo "== diag: k3 MA60 =="
run cg599_ma60_k3 3 "--gate-rule index_trend --gate-index KOSPI --gate-index-ma 60"
echo "== by-fold (judged cell) =="
docker exec stock_xgboost_ml sh -c "cd /app && python -c \"
import json
d=json.load(open('/app/reports/overnight/cg599_ma60_k5.json'))
print('gate', d.get('gate'))
for cap,fs in d.get('by_fold',{}).items():
    for f,s in fs.items(): print('fold',f,'n',s.get('n_sessions'),'avg',s.get('avg_pct'),'t',s.get('t_stat'),'halves',s.get('halves'))
\""
