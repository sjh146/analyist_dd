#!/usr/bin/env bash
# CG579 러너 — CG576 의 익일시가 라벨 우위(entry=close·exit=next_open, Δ+0.3543%p t 3.78)가
# '종가 매수' 전제에서만 존재한다는 CG577 결과를 받아, **실제로 집을 수 있는 종목군**에서도 남는지 본다.
#
# 배경(실측 2026-11-30 02:12 CG577): 진입을 next_open 으로 바꾸면 Δ 가 사라진다
#   A) 익일시가 매수 → 당일 종가 청산(단타 경로): k=10 Δ−0.0908%p(t −0.81, 2/5, halves +0.150/−0.331)
#   B) 익일시가 매수 → 익일시가 청산(1일 보유):     k=10 Δ+0.111%p(t 0.76)
#   → 즉 알파는 **종가→익일시가 갭** 자체이고, 종가에 사야만 잡힌다.
#   종가 매수는 KRX 시간외 종가매매(15:40~16:00, 종가 체결)로 가능하나 **체결은 유동성에 좌우**된다.
# → 그래서 유동성 계층(10억/50억/100억)·가격상한(5만원)·k 격자로 Δ 가 유지되는지, 그리고
#   실계좌 24.7만원 정수주 제약(capital_topk_sim)에서 계좌 수익률이 남는지 측정한다.
#
# 판정 파일(구동기 metric=money_pair) = 유동성 50억 계층(시간외 종가 체결 최소선).
set -euo pipefail
cd /home/jhshi/analyist_dd

A=scripts/_cg576_LBL_overnight_h1.jsonl
C=scripts/_cg576_LBL_close_h1.jsonl
for f in "$A" "$C"; do [ -s "$f" ] || { echo "치명: 덤프 없음 $f"; exit 1; }; done

run_money () {  # $1=tag $2=min-value $3=extra args
  docker exec stock_xgboost_ml sh -c "cd /app && python scripts/fillable_topk_expectancy.py \
    --arm-jsonl /app/scripts/_cg576_LBL_overnight_h1.jsonl --arm-tag LBL_overnight_h1 \
    --control-jsonl /app/scripts/_cg576_LBL_close_h1.jsonl --control-tag LBL_close_h1 \
    --k 3,5,10 --entry close --exit next_open --horizon 1 --max-day-chg 25 --min-value $2 $3 \
    --json-out /app/reports/overnight/cg579_money_$1.json"
}

echo "[$(date '+%F %T')] CG579 ① 유동성 10억(기준 재현)"
run_money v1e9 1e9 ""
echo "[$(date '+%F %T')] CG579 ② 유동성 50억(시간외 종가 체결 최소선 = 판정)"
run_money v5e9 5e9 ""
echo "[$(date '+%F %T')] CG579 ③ 유동성 100억"
run_money v1e10 1e10 ""
echo "[$(date '+%F %T')] CG579 ④ 50억 + 가격 ≤ 5만원(24.7만원 계좌에서 정수주 매수 가능)"
run_money v5e9_p50k 5e9 "--max-price 50000"

echo "[$(date '+%F %T')] CG579 ⑤ 자본 제약 시뮬(24.7만원·k 4/10·정수주)"
docker exec stock_xgboost_ml sh -c 'cd /app && python scripts/capital_topk_sim.py \
  --arm-jsonl /app/scripts/_cg576_LBL_overnight_h1.jsonl --arm-tag LBL_overnight_h1 \
  --k 4 --entry close --exit next_open --horizon 1 --min-value 5e9 \
  --capitals 247000,1000000 --json-out /app/reports/overnight/cg579_capital_k4.json'
docker exec stock_xgboost_ml sh -c 'cd /app && python scripts/capital_topk_sim.py \
  --arm-jsonl /app/scripts/_cg576_LBL_overnight_h1.jsonl --arm-tag LBL_overnight_h1 \
  --k 10 --entry close --exit next_open --horizon 1 --min-value 5e9 \
  --capitals 247000,1000000 --json-out /app/reports/overnight/cg579_capital_k10.json'

cp -f services/xgboost-ml/reports/overnight/cg579_money_v5e9.json \
      services/xgboost-ml/reports/overnight/cg579_money.json
echo "[$(date '+%F %T')] CG579 완료"
